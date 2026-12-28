const COOKIE='pixelmail_session', EXP=7*24*3600*1000;
const CSP="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'";
function resp(data,status=200,extra={}){return new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':CSP,'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer',...extra}})}
function page(data,status=200,extra={}){return new Response(data,{status,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':CSP,'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer',...extra}})}
function hex(x){return Array.from(new Uint8Array(x),b=>b.toString(16).padStart(2,'0')).join('')}
async function hash(s){return hex(await crypto.subtle.digest('SHA-256',bytes(s)))}
async function sign(secret,s){const k=await crypto.subtle.importKey('raw',bytes(secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);return hex(await crypto.subtle.sign('HMAC',k,bytes(s)))}
function eq(a,b){if(typeof a!=='string'||typeof b!=='string'||a.length!==b.length)return false;let d=0;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0}
async function authorized(req,env){if(!env.APP_TOKEN||env.APP_TOKEN.length<32)return false;const entry=(req.headers.get('Cookie')||'').split(';').map(x=>x.trim()).find(x=>x.startsWith(COOKIE+'='));if(!entry)return false;const [stamp,nonce,sig]=entry.slice(COOKIE.length+1).split('.');if(!sig||!stamp||!nonce||Math.abs(now()-Number(stamp))>EXP||Number(stamp)>now()+1000)return false;return eq(sig,await sign(env.APP_TOKEN,stamp+'.'+nonce))}
class RequestLimit extends Error{}
async function readBounded(req,max){
 const declared=Number(req.headers.get('Content-Length')||0);
 if(!Number.isSafeInteger(declared)||declared<0)throw new Error('Invalid request');
 if(declared>max)throw new RequestLimit('Request too large');
 if(!req.body)return '';
 const reader=req.body.getReader(), chunks=[];let total=0;
 try{for(;;){const {value,done}=await reader.read();if(done)break;total+=value.length;
 if(total>max){await reader.cancel();throw new RequestLimit('Request too large')}chunks.push(value)}}
 finally{reader.releaseLock()}
 const out=new Uint8Array(total);let offset=0;for(const c of chunks){out.set(c,offset);offset+=c.length}
 return dec.decode(out)
}
async function boundedJSON(req){let obj;try{obj=JSON.parse(await readBounded(req,8*1024*1024))}catch(e){if(e instanceof RequestLimit)throw e;throw new Error('Invalid JSON request')}
 if(!obj||typeof obj!=='object'||Array.isArray(obj))throw new Error('Invalid JSON request');return obj}
function sameOrigin(req){const o=req.headers.get('Origin');return (!o||o===new URL(req.url).origin)&&req.headers.get('Sec-Fetch-Site')!=='cross-site'}
function loginPage(status=200){return page(loginHTML(),status,{'Referrer-Policy':'same-origin'})}
function loginHTML(){return '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PixelMail Cloud</title><style>body{font:16px system-ui;background:#f4f3ef;color:#214c43;display:grid;place-items:center;min-height:90vh}main{background:white;padding:2rem;width:min(400px,90vw);border-radius:14px;box-shadow:0 12px 45px #14382222}input,button,select{font:inherit;padding:.75rem;border-radius:8px;border:1px solid #d5dad6;margin:.5rem 0;width:100%}button{background:#214c43;color:white}h1{font-family:Georgia}</style><main><h1>PixelMail Cloud</h1><select id="language"><option value="auto" data-i18n="Авто">Auto</option><option value="ru">Русский</option><option value="en">English</option><option value="es">Español</option><option value="de">Deutsch</option></select><form method="post" action="/login"><label data-i18n="Ключ доступа">Access key</label><input type="password" name="token" autocomplete="current-password" required><button data-i18n="Войти">Sign in</button></form></main><script src="/i18n.js"></script><script src="/login.js"></script></html>'}
function normalizeDraft(d){if(!d||typeof d!=='object')throw new Error('Invalid draft');const files=Array.isArray(d.files)?d.files:[];if(files.length>10||files.some(f=>!f||typeof f.base64!=='string'||!/^[A-Za-z0-9+/]*={0,2}$/.test(f.base64)||f.base64.length%4)||files.reduce((n,f)=>n+Math.ceil(f.base64.length*3/4),0)>MAX_ATTACH)throw new Error('Attachment limit 5 MB');
 const body=String(d.body||'');if(body.length>100000)throw new Error('Body too long');
 return {to:address(d.to),subject:validate(d.subject,180),body,messageId:validate(d.messageId||'',500),references:validate(d.references||'',2000),files:files.map(f=>({name:safeFilename(f.name),base64:f.base64}))}}
async function makeDraft(env,j){let d={to:j.to,subject:j.subject,body:j.body,files:j.files,messageId:'',references:''};if(j.reply&&isDemo(env)){if(j.reply.folder!=='INBOX'||String(j.reply.epoch)!=='1'||String(j.reply.uid)!=='1')throw new Error('Demo message not found');d.to=DEMO_MESSAGE.replyTo;d.subject='Re: '+DEMO_MESSAGE.subject;d.messageId=DEMO_MESSAGE.messageId}else if(j.reply){const im=await IMAP.open(env);try{const m=parse(await im.raw(j.reply.folder,j.reply.epoch,j.reply.uid));d.to=dest(m.replyTo);d.subject=/^re:/i.test(m.subject)?m.subject:'Re: '+m.subject;d.messageId=m.messageId;d.references=m.references}finally{await im.close()}}
 d=normalizeDraft(d);const id=crypto.randomUUID(),timestamp=now(),digest=await hash(JSON.stringify(d)),signature=await sign(env.APP_TOKEN,id+'.'+timestamp+'.'+digest);return {id,timestamp,digest,signature,draft:d}}
async function dbReady(env){if(!env.MAIL_DB)throw new Error('Sending disabled until idempotency database is configured');await env.MAIL_DB.prepare('CREATE TABLE IF NOT EXISTS sent_jobs (id TEXT PRIMARY KEY, status TEXT NOT NULL, message_id TEXT, created TEXT NOT NULL)').run()}
function isDemo(env){return env.DEMO_MODE==='1'}
function cloudAccount(env){return isDemo(env)?'demo@example.test':env.MAIL_USER}
const DEMO_MESSAGE={folder:'INBOX',epoch:'1',uid:'1',from:'archive@example.test',to:'demo@example.test',replyTo:'archive@example.test',subject:'PixelMail demo',date:'2026-12-28',messageId:'<demo@example.test>',references:'',body:'Synthetic demonstration. No real email.',files:[]};
async function sendDraft(env,j){const d=normalizeDraft(j.draft);if(!/^[a-f0-9-]{36}$/.test(j.id)||!Number.isSafeInteger(j.timestamp)||now()-j.timestamp>3600000||j.timestamp>now()+1000)throw new Error('Draft expired');const digest=await hash(JSON.stringify(d));if(!eq(digest,j.digest)||!eq(j.signature,await sign(env.APP_TOKEN,j.id+'.'+j.timestamp+'.'+digest)))throw new Error('Draft changed');const m=message({...env,MAIL_USER:cloudAccount(env)},d);await dbReady(env);const claim=await env.MAIL_DB.prepare("INSERT OR IGNORE INTO sent_jobs(id,status,created,message_id) VALUES (?,'sending',?,?)").bind(j.id,new Date().toISOString(),m.mid).run();if(claim.meta.changes!==1)throw new Error('Duplicate or uncertain send; inspect Sent folder');if(isDemo(env)){await env.MAIL_DB.prepare("UPDATE sent_jobs SET status='demo_sent' WHERE id=?").bind(j.id).run();return {status:'demo_sent',messageId:m.mid}}try{await smtp(env,m)}catch{await env.MAIL_DB.prepare("UPDATE sent_jobs SET status='unknown' WHERE id=?").bind(j.id).run();return {status:'unknown',warning:'SMTP result uncertain. Check Sent; never retry automatically.'}}
 // SMTP has accepted the message. Keep the claim even if the ledger or Sent-folder copy fails.
 let ledgerUpdated=true;try{await env.MAIL_DB.prepare("UPDATE sent_jobs SET status='sent' WHERE id=?").bind(j.id).run()}catch{ledgerUpdated=false}
 let sentCopy=false;try{const im=await IMAP.open(env);try{await im.saveSent(m);sentCopy=true}finally{await im.close()}}catch{}
 return {status:'sent',messageId:m.mid,sentCopy,ledgerUpdated,...(!sentCopy?{warning:'SMTP accepted; Sent copy not confirmed. Do not resend.'}:{}),...(!ledgerUpdated?{ledgerWarning:'Send ledger update not confirmed. Do not resend.'}:{})}}
function mailboxReady(env){if(isDemo(env)){if(env.MAIL_USER||env.MAIL_PASSWORD)throw new Error('Remove real mailbox settings before demo');return}if(!env.MAIL_USER||!env.MAIL_PASSWORD)throw new Error('Mail not configured yet');address(env.MAIL_USER);if(!['mail.ru','bk.ru','inbox.ru','list.ru','internet.ru'].includes(env.MAIL_USER.toLowerCase().split('@')[1]))throw new Error('Provider not configured')}
export default {async fetch(req,env){
 const u=new URL(req.url);const path=u.pathname;
 if(path==='/i18n.js'||path==='/login.js'||path==='/app.js'){const body=path==='/i18n.js'?I18N_JS:path==='/login.js'?'PixelI18n.apply(document);':CLOUD_JS;return new Response(body,{headers:{'Content-Type':'application/javascript; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}})}
 if(path==='/login'&&req.method==='POST'){
  if(!sameOrigin(req)||!env.APP_TOKEN||env.APP_TOKEN.length<32)return loginPage(403);
  let x;try{x=new URLSearchParams(await readBounded(req,4096))}catch{return loginPage(400)}if(!eq(await hash(String(x.get('token')||'')),await hash(env.APP_TOKEN)))return loginPage(401);
  const stamp=String(now()),nonce=crypto.randomUUID(),sig=await sign(env.APP_TOKEN,stamp+'.'+nonce);
  return new Response(null,{status:303,headers:{Location:'/', 'Set-Cookie':COOKIE+'='+stamp+'.'+nonce+'.'+sig+'; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=604800','Cache-Control':'no-store'}})
 }
 const auth=await authorized(req,env);
 if(path==='/'&&req.method==='GET')return auth?page(CLOUD_HTML):loginPage();
 if(!auth)return resp({error:'Access denied'},401);
 if(req.method!=='POST'||!sameOrigin(req)||req.headers.get('X-PixelMail-Request')!=='1')return resp({error:'Forbidden'},403);
 if(path==='/api/logout')return resp({ok:true},200,{'Set-Cookie':COOKIE+'=; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=0'});
 if(path==='/api/status')return resp({configured:isDemo(env)?!env.MAIL_USER&&!env.MAIL_PASSWORD:!!(env.MAIL_USER&&env.MAIL_PASSWORD),account:cloudAccount(env)||'',sendReady:!!env.MAIL_DB,demo:isDemo(env)});
 try{
  mailboxReady(env);const cl=Number(req.headers.get('Content-Length')||0);if(cl>8*1024*1024)return resp({error:'Request too large'},413);
  const j=await boundedJSON(req);
  if(path==='/api/draft')return resp(await makeDraft(env,j));
  if(path==='/api/send')return resp(await sendDraft(env,j));
  if(!['/api/folders','/api/search','/api/read','/api/raw','/api/attachment'].includes(path))return resp({error:'Not found'},404);
  if(isDemo(env)){if(path==='/api/folders')return resp([{id:'INBOX',name:'INBOX',flags:''}]);if(path==='/api/search')return resp([DEMO_MESSAGE].filter(m=>!j.query||JSON.stringify(m).toLowerCase().includes(String(j.query).toLowerCase())));if(path==='/api/read'&&j.folder==='INBOX'&&String(j.epoch)==='1'&&String(j.uid)==='1')return resp(DEMO_MESSAGE);return resp({error:'Not available in demo'},400)}
  const im=await IMAP.open(env);
  try{
   if(path==='/api/folders')return resp(await im.folders());
   if(path==='/api/search')return resp(await im.search(j.folder||'INBOX',validate(j.query||''),Number(j.limit)||30));
   const raw=await im.raw(j.folder,String(j.epoch),String(j.uid));
   if(path==='/api/raw')return new Response(raw,{headers:{'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="message.eml"','Cache-Control':'no-store'}});
   if(path==='/api/attachment'){const f=mimeParts(raw).files[Number(j.index)];if(!f)throw new Error('Attachment not found');return new Response(f.data,{headers:{'Content-Type':'application/octet-stream','Content-Disposition':"attachment; filename*=UTF-8''"+encodeURIComponent(f.name),'Cache-Control':'no-store'}})}
   return resp(parse(raw))
  }finally{await im.close()}
 }catch(e){if(e instanceof RequestLimit)return resp({error:'Request too large'},413);return resp({error:e instanceof ProtocolError?'Mail connection failed; check configuration and provider':String(e.message||'Request failed').slice(0,200)},400)}
}};
