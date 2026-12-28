import { connect } from 'cloudflare:sockets';
const enc=new TextEncoder(), dec=new TextDecoder();
const MAX_MAIL=10*1024*1024, MAX_ATTACH=5*1024*1024;
const now=()=>Date.now(), bytes=s=>enc.encode(s);
class ProtocolError extends Error{}
const validate=(s,max=300)=>{s=String(s??'');if(s.length>max||/[\r\n\0]/.test(s))throw new Error('Invalid parameter');return s};
const q=s=>'"'+validate(s).replace(/\\/g,'\\\\').replace(/"/g,'\\"')+'"';
const address=s=>{s=validate(s,254).trim();if(!/^[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(s))throw new Error('Invalid address');return s};
const base64=x=>{let s='';for(let i=0;i<x.length;i+=0x4000)s+=String.fromCharCode(...x.subarray(i,i+0x4000));return btoa(s)};
const unb64=s=>Uint8Array.from(atob(s.replace(/\s+/g,'')),c=>c.charCodeAt(0));
const safeFilename=s=>String(s||'attachment').replace(/[\x00-\x1f<>:"/\\|?*]/g,'_').slice(0,160);
function concat(a,b){const x=new Uint8Array(a.length+b.length);x.set(a);x.set(b,a.length);return x}
class Conn{
 constructor(sock){this.sock=sock;this.reader=sock.readable.getReader();this.writer=sock.writable.getWriter();this.buf=new Uint8Array(0);this.dead=now()+18000}
 static async open(host,port){const s=connect({hostname:host,port},{secureTransport:'on',allowHalfOpen:false});const c=new Conn(s);await c.timed(s.opened);return c}
 async timed(p){let t;try{return await Promise.race([p,new Promise((_,rej)=>t=setTimeout(()=>rej(new ProtocolError('timeout')),Math.max(1,this.dead-now())))])}finally{clearTimeout(t)}}
 async more(){const r=await this.timed(this.reader.read());if(r.done)throw new ProtocolError('Unexpected EOF');this.buf=concat(this.buf,r.value);if(this.buf.length>MAX_MAIL+65536)throw new ProtocolError('Mail too large')}
 async line(){for(;;){let i=this.buf.indexOf(10);if(i>=0){const line=this.buf.slice(0,i+1);this.buf=this.buf.slice(i+1);return dec.decode(line).replace(/\r?\n$/,'')}if(this.buf.length>65536)throw new ProtocolError('Line too long');await this.more()}}
 async exact(n){if(n<0||n>MAX_MAIL)throw new ProtocolError('Message limit');while(this.buf.length<n)await this.more();const b=this.buf.slice(0,n);this.buf=this.buf.slice(n);return b}
 async write(s){await this.timed(this.writer.write(typeof s==='string'?bytes(s):s))}
 async close(){try{this.reader.releaseLock()}catch{}try{this.writer.releaseLock()}catch{}try{await this.sock.close()}catch{}}
}
class IMAP{
 constructor(c){this.c=c;this.i=0}
 async cmd(text){const tag='P'+(++this.i);await this.c.write(tag+' '+text+'\r\n');let lines=[],literals=[];
  for(let n=0;n<10000;n++){const l=await this.c.line();lines.push(l);if(l.startsWith(tag+' ')){if(!l.startsWith(tag+' OK'))throw new ProtocolError('IMAP rejected command');return {lines,literals}}const m=/\{(\d+)\+?\}$/.exec(l);if(m)literals.push({line:l,bytes:await this.c.exact(Number(m[1]))})}throw new ProtocolError('Response limit');
 }
 static async open(env){const c=await Conn.open('imap.mail.ru',993);try{const greeting=await c.line();if(!greeting.startsWith('* OK'))throw new ProtocolError('IMAP greeting invalid');const imap=new IMAP(c);await imap.cmd('LOGIN '+q(env.MAIL_USER)+' '+q(env.MAIL_PASSWORD));return imap}catch(e){await c.close();throw e}}
 async folders(){const r=await this.cmd('LIST "" "*"');return r.lines.flatMap(l=>{const m=/^\* LIST \(([^)]*)\) (?:"[^"]*"|NIL) (.+)$/i.exec(l);if(!m||/\\Noselect/i.test(m[1]))return [];let id=m[2];if(id.startsWith('"')&&id.endsWith('"'))id=id.slice(1,-1).replace(/\\(.)/g,'$1');return [{id,name:decodeFolder(id),flags:m[1]}]})}
 async examine(folder,epoch){const folders=await this.folders();if(!folders.some(f=>f.id===folder))throw new Error('Folder not found');const r=await this.cmd('EXAMINE '+q(folder));const match=r.lines.join('\n').match(/\[UIDVALIDITY (\d+)\]/);if(!match||epoch!=null&&String(epoch)!==match[1])throw new Error('Folder changed; refresh');return match[1]}
 async search(folder,query,limit=30){const epoch=await this.examine(folder);const m=/^(from|to|subject|body):(.+)$/i.exec(query);const field=m?m[1].toUpperCase():'TEXT';let term=m?m[2]:query;let r=await this.cmd('UID SEARCH '+(term?'CHARSET UTF-8 '+field+' '+q(term):'ALL'));const list=r.lines.find(x=>x.startsWith('* SEARCH'))||'';const ids=list.slice(8).trim().split(/\s+/).filter(x=>/^\d+$/.test(x)).slice(-Math.min(50,Math.max(1,limit))).reverse();if(!ids.length)return [];
  r=await this.cmd('UID FETCH '+ids.join(',')+' (UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE MESSAGE-ID REPLY-TO)])');return r.literals.flatMap(p=>{const id=p.line.match(/\bUID (\d+)/);if(!id)return [];const h=headers(dec.decode(p.bytes));return [{folder,epoch,uid:id[1],from:decodeWords(h.from||''),to:decodeWords(h.to||''),subject:decodeWords(h.subject||''),date:h.date||'',unread:!p.line.includes('\\Seen')}]})
 }
 async raw(folder,epoch,uid){await this.examine(folder,epoch);if(!/^\d+$/.test(uid))throw new Error('Invalid UID');const sz=await this.cmd('UID FETCH '+uid+' (RFC822.SIZE)');const m=sz.lines.join('\n').match(/RFC822.SIZE (\d+)/);if(!m||+m[1]>MAX_MAIL)throw new Error('Message over 10 MB or unavailable');const r=await this.cmd('UID FETCH '+uid+' (BODY.PEEK[])');if(r.literals.length!==1)throw new Error('Message not found');return r.literals[0].bytes}
 async append(folder,mime){
  const payload=bytes(mime),tag='P'+(++this.i);
  await this.c.write(tag+' APPEND '+q(folder)+' (\\Seen) {'+payload.length+'}\r\n');
  let ready=false;
  for(let n=0;n<1000;n++){
   const line=await this.c.line();
   if(line.startsWith(tag+' '))throw new ProtocolError('IMAP APPEND rejected');
   if(line.startsWith('+')){ready=true;break}
  }
  if(!ready)throw new ProtocolError('IMAP APPEND response limit');
  await this.c.write(payload);await this.c.write('\r\n');
  for(let n=0;n<1000;n++){
   const line=await this.c.line();
   if(line.startsWith(tag+' ')){if(!line.startsWith(tag+' OK'))throw new ProtocolError('IMAP APPEND rejected');return}
  }
  throw new ProtocolError('IMAP APPEND response limit')
 }
 async saveSent(m){
  const fs=await this.folders();
  const f=fs.find(x=>/(?:^|\s)\\Sent(?:\s|$)/i.test(x.flags))||
   fs.find(x=>['sent','sent mail','sent items','отправленные','отправлено'].includes(x.name.trim().toLowerCase()));
  if(!f)throw new ProtocolError('Sent folder not found');
  await this.cmd('EXAMINE '+q(f.id));
  const result=await this.cmd('UID SEARCH HEADER Message-ID '+q(m.mid));
  const list=result.lines.find(x=>/^\* SEARCH(?:\s|$)/i.test(x));
  if(!list)throw new ProtocolError('Sent lookup not confirmed');
  if(/^\* SEARCH\s+\d/i.test(list))return;
  await this.append(f.id,m.mime)
 }
 async close(){try{await this.cmd('LOGOUT')}catch{}await this.c.close()}
}
function decodeFolder(s){return s.replace(/&([^&-]*)-/g,(_,v)=>{if(!v)return '&';try{return new TextDecoder('utf-16be').decode(unb64(v.replace(/,/g,'/').padEnd(Math.ceil(v.length/4)*4,'=')))}catch{return v}})}
function headers(s){const h={};for(const l of s.replace(/\r?\n[ \t]+/g,' ').split(/\r?\n/)){const p=l.indexOf(':');if(p>0){const k=l.slice(0,p).toLowerCase();h[k]=(h[k]?h[k]+' ':'')+l.slice(p+1).trim()}}return h}
function decodeCharset(b,charset='utf-8'){try{return new TextDecoder(charset).decode(b)}catch{return dec.decode(b)}}
function qp(s){let out=[];s=s.replace(/=\r?\n/g,'');for(let i=0;i<s.length;i++){if(s[i]==='='&&/^[a-f0-9]{2}$/i.test(s.slice(i+1,i+3))){out.push(parseInt(s.slice(i+1,i+3),16));i+=2}else out.push(s.charCodeAt(i)&255)}return Uint8Array.from(out)}
function decodeWords(s){return s.replace(/=\?([^?]+)\?([BQ])\?([^?]+)\?=/gi,(_,cs,mode,val)=>{try{return decodeCharset(mode.toUpperCase()==='B'?unb64(val):qp(val.replace(/_/g,' ')),cs)}catch{return val}})}
function param(s,k){const m=new RegExp('(?:^|;)\\s*'+k+'\\s*=\\s*(?:"([^"]*)"|([^;]*))','i').exec(s);return (m?.[1]||m?.[2]||'').trim()}
function textHTML(s){return s.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'').replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi,'').replace(/<\/?(p|div|br|tr|li)\b[^>]*>/gi,'\n').replace(/<[^>]+>/g,'').replace(/&nbsp;/g,' ').replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>')}
function splitMessage(s){const m=/\r?\n\r?\n/.exec(s);return m?[s.slice(0,m.index),s.slice(m.index+m[0].length)]:[s,'']}
function mimeParts(raw){const latin=Array.from(raw.subarray(0,0)); // MIME is walked as ISO-8859-1 bytes, not HTML.
 let s='';for(let i=0;i<raw.length;i+=0x4000)s+=String.fromCharCode(...raw.subarray(i,i+0x4000));
 let result={h:{},plain:[],html:[],files:[]};
 function walk(t,depth=0){if(depth>12)return;const [head,body]=splitMessage(t),h=headers(head);if(depth===0)result.h=h;const ct=h['content-type']||'text/plain',disp=h['content-disposition']||'',boundary=param(ct,'boundary');
  if(ct.toLowerCase().startsWith('multipart/')&&boundary){for(const x of body.split('--'+boundary).slice(1)){if(x.startsWith('--'))break;walk(x.replace(/^\r?\n/,'').replace(/\r?\n$/,''),depth+1)}return}
  let data;try{const trans=(h['content-transfer-encoding']||'').toLowerCase();data=trans==='base64'?unb64(body):trans==='quoted-printable'?qp(body):Uint8Array.from(body,c=>c.charCodeAt(0)&255)}catch{return}
  let filename=param(disp,'filename')||param(ct,'name');if(filename||/attachment/i.test(disp)||!ct.toLowerCase().startsWith('text/')){result.files.push({name:safeFilename(decodeWords(filename||'attachment')),type:ct.split(';')[0],data});return}
  const text=decodeCharset(data,param(ct,'charset')||'utf-8');if(ct.toLowerCase().startsWith('text/html'))result.html.push(textHTML(text));else result.plain.push(text)
 }
 walk(s);return result
}
function parse(raw){const r=mimeParts(raw),h=r.h;return {from:decodeWords(h.from||''),to:decodeWords(h.to||''),replyTo:decodeWords(h['reply-to']||h.from||''),subject:decodeWords(h.subject||''),date:h.date||'',messageId:h['message-id']||'',references:h.references||'',body:(r.plain.join('\n')||r.html.join('\n')).slice(0,200000),files:r.files.map((f,i)=>({i,name:f.name,size:f.data.length,type:f.type}))}}
function dest(s){const m=/<([^<>]+)>/.exec(s);return address(m?m[1]:s)}
const subjectWord=s=>'=?UTF-8?B?'+base64(bytes(s))+'?=';
const wrap64=s=>s.match(/.{1,76}/g)?.join('\r\n')||'';
function message(env,d){
 const from=address(env.MAIL_USER),to=address(d.to),sub=validate(d.subject,180),mid='<'+crypto.randomUUID()+'.pixelmail@bk.ru>',b='pixelmail-'+crypto.randomUUID(),lines=['From: '+from,'To: '+to,'Subject: '+subjectWord(sub),'Date: '+new Date().toUTCString(),'Message-ID: '+mid,'MIME-Version: 1.0'];
 if(d.messageId){lines.push('In-Reply-To: '+validate(d.messageId,500));lines.push('References: '+validate((d.references+' '+d.messageId).trim(),2500))}
 const body=wrap64(base64(bytes(String(d.body||'').slice(0,100000))));
 if(!d.files?.length){lines.push('Content-Type: text/plain; charset=UTF-8','Content-Transfer-Encoding: base64','',body,'')}
 else{lines.push('Content-Type: multipart/mixed; boundary="'+b+'"','','--'+b,'Content-Type: text/plain; charset=UTF-8','Content-Transfer-Encoding: base64','',body,'');
  for(const f of d.files){const name=safeFilename(f.name),filename=encodeURIComponent(name).replace(/['()*]/g,c=>'%'+c.charCodeAt(0).toString(16));lines.push('--'+b,'Content-Type: application/octet-stream','Content-Transfer-Encoding: base64',"Content-Disposition: attachment; filename*=UTF-8''"+filename,'',wrap64(f.base64),'')}
  lines.push('--'+b+'--','')
 }return {mid,mime:lines.join('\r\n'),from,to};
}
async function smtp(env,m){const c=await Conn.open('smtp.mail.ru',465);async function response(expected){let l=await c.line();const code=Number(l.slice(0,3));while(l[3]==='-')l=await c.line();if(!expected.includes(code))throw new ProtocolError('SMTP '+code);return code}
 async function send(line,codes){await c.write(line+'\r\n');return response(codes)}
 try{await response([220]);await send('EHLO pixelmail.local',[250]);await send('AUTH PLAIN '+base64(bytes('\0'+env.MAIL_USER+'\0'+env.MAIL_PASSWORD)),[235]);await send('MAIL FROM:<'+m.from+'>',[250]);await send('RCPT TO:<'+m.to+'>',[250,251]);await send('DATA',[354]);await c.write(m.mime.replace(/(^|\r\n)\./g,'$1..')+(m.mime.endsWith('\r\n')?'':'\r\n')+'.\r\n');await response([250]);try{await send('QUIT',[221])}catch{}return true}finally{await c.close()}
}
