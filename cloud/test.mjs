import assert from 'node:assert/strict';
import fs from 'node:fs';
import {webcrypto} from 'node:crypto';
if (!globalThis.crypto) globalThis.crypto=webcrypto;
const src=fs.readFileSync(new URL('./worker.js',import.meta.url),'utf8').replace("import { connect } from 'cloudflare:sockets';","const connect=(...args)=>{if(!globalThis.pixelmailTestConnect)throw new Error('Tests must not open sockets');return globalThis.pixelmailTestConnect(...args)};");
const {default:worker}=await import('data:text/javascript;base64,'+Buffer.from(src).toString('base64'));
const base='https://example.test';
const env={APP_TOKEN:'test-only-not-real-secret-0123456789'};
const post=(path,body,cookie,origin=base)=>worker.fetch(new Request(base+path,{method:'POST',headers:{Origin:origin,'Content-Type':'application/json','X-PixelMail-Request':'1',...(cookie?{Cookie:cookie}:{})},body:JSON.stringify(body)}),env);
assert.equal((await post('/api/status',{})).status,401);
const login=await worker.fetch(new Request(base+'/login',{method:'POST',headers:{Origin:base},body:new URLSearchParams({token:env.APP_TOKEN})}),env);
assert.equal(login.status,303);
const cookie=login.headers.get('Set-Cookie').split(';')[0];
assert.ok(cookie.startsWith('pixelmail_session='));
assert.equal((await post('/api/status',{},cookie,'https://other.test')).status,403);
assert.equal((await (await post('/api/status',{},cookie)).json()).configured,false);
assert.equal((await post('/api/send',{},cookie)).status,400);
assert.equal((await worker.fetch(new Request(base+'/i18n.js'),env)).status,200);
assert.equal((await post('/api/status',{},cookie+'x')).status,401);
console.log('7 cloud authentication and fail-closed checks passed');
const tooLong=await worker.fetch(new Request(base+'/login',{method:'POST',headers:{Origin:base},body:new URLSearchParams({token:'x'.repeat(5000)})}),env);
assert.equal(tooLong.status,400);
env.MAIL_USER='demo@bk.ru'; env.MAIL_PASSWORD='demo-only';
const draft=await post('/api/draft',{to:'recipient@example.test',subject:'Offline',body:'test',files:[]},cookie);
assert.equal(draft.status,200);
const signed=await draft.json();
assert.ok(signed.signature);
assert.equal((await post('/api/send',{...signed,draft:{...signed.draft,body:'modified'}},cookie)).status,400);
assert.equal((await post('/api/send',signed,cookie)).status,400);
const bad=await worker.fetch(new Request(base+'/api/send',{method:'POST',headers:{Origin:base,Cookie:cookie,'X-PixelMail-Request':'1'},body:'{bad'}),env);
assert.equal(bad.status,400);
const large=await worker.fetch(new Request(base+'/api/draft',{method:'POST',headers:{Origin:base,Cookie:cookie,'X-PixelMail-Request':'1'},body:'x'.repeat(8*1024*1024+1)}),env);
assert.equal(large.status,413);
console.log('6 additional cloud security checks passed (offline)');
delete env.MAIL_USER;delete env.MAIL_PASSWORD;
env.DEMO_MODE='1';
const jobs=new Map();
env.MAIL_DB={prepare(sql){return {bind(...args){this.args=args;return this},async run(){if(sql.startsWith('INSERT')){if(jobs.has(this.args[0]))return {meta:{changes:0}};jobs.set(this.args[0],'sending');return {meta:{changes:1}}}if(sql.includes("status='demo_sent'"))jobs.set(this.args[0],'demo_sent');return {meta:{changes:1}}}}}};
const stat=await (await post('/api/status',{},cookie)).json();
assert.equal(stat.demo,true);assert.equal(stat.configured,true);assert.equal(stat.sendReady,true);
const dd=await (await post('/api/draft',{to:'recipient@example.test',subject:'Live demo',body:'No email',files:[]},cookie)).json();
const demo=await post('/api/send',dd,cookie);
assert.equal((await demo.json()).status,'demo_sent');
assert.equal((await post('/api/send',dd,cookie)).status,400);
assert.equal(jobs.get(dd.id),'demo_sent');
assert.equal((await (await post('/api/read',{folder:'INBOX',epoch:'1',uid:'1'},cookie)).json()).body,'Synthetic demonstration. No real email.');
env.MAIL_USER='demo@bk.ru';
assert.equal((await post('/api/draft',{to:'recipient@example.test',subject:'x',body:'x'},cookie)).status,400);
assert.equal((await worker.fetch(new Request(base+'/'),env)).headers.get('Referrer-Policy'),'same-origin');
console.log('7 isolated demo/ledger/login-policy checks passed');

// Full API send path with in-memory protocol sockets. No network or real credentials.
delete env.DEMO_MODE;env.MAIL_USER='demo@bk.ru';env.MAIL_PASSWORD='demo-only';
let mode='ok',smtpMime='',appendMime='',sockets=[],writes=[],expectedLength=0,staged=null;
function mockSocket({hostname}){
 const smtp=hostname==='smtp.mail.ru',encoder=new TextEncoder(),decoder=new TextDecoder();
 sockets.push(hostname);
 let control,closed=false;
 const push=x=>control.enqueue(encoder.encode(x));
 const readable=new ReadableStream({start(c){control=c;push(smtp?'220 ready\r\n':'* OK ready\r\n')}});
 const writable=new WritableStream({write(chunk){
  const line=decoder.decode(chunk);writes.push({hostname,line});
  if(smtp){
   if(line.startsWith('EHLO '))push('250 ready\r\n');
   else if(line.startsWith('AUTH '))push('235 ok\r\n');
   else if(line.startsWith('MAIL FROM:')||line.startsWith('RCPT TO:'))push('250 ok\r\n');
   else if(line==='DATA\r\n')push('354 go\r\n');
   else if(line==='QUIT\r\n')push('221 bye\r\n');
   else {assert.ok(line.endsWith('.\r\n'));smtpMime=line.slice(0,-3);push(mode==='smtpFail'?'550 rejected\r\n':'250 sent\r\n')}
  }else{
   if(staged){if(staged.payload){assert.equal(line,'\r\n');appendMime=staged.payload;push(staged.tag+(mode==='appendFail'?' NO append rejected\r\n':' OK appended\r\n'));staged=null}
    else {assert.equal(chunk.length,expectedLength);staged.payload=line}return}
   const [tag,op]=line.split(' ');
   if(op==='LOGIN')push(tag+' OK login\r\n');
   else if(op==='LIST'){
    const folder=mode==='fallback'?'* LIST () "/" "Sent Mail"':mode==='missing'?'* LIST () "/" Archive':'* LIST (\\HasNoChildren \\sEnT) "/" "Special Sent"';
    push('* LIST () "/" INBOX\r\n'+folder+'\r\n'+tag+' OK list\r\n')}
   else if(op==='EXAMINE'){assert.ok(line.includes(mode==='fallback'?'"Sent Mail"':'"Special Sent"'));push('* 5 EXISTS\r\n'+tag+' OK examined\r\n')}
   else if(op==='UID'){assert.ok(line.includes('SEARCH HEADER Message-ID'));assert.ok(smtpMime.includes('Message-ID: '+line.match(/"<([^>]+)>"/)[0].slice(1,-1)));push('* SEARCH'+(mode==='existing'?' 7':'')+'\r\n'+tag+' OK search\r\n')}
   else if(op==='APPEND'){assert.ok(line.includes('(\\Seen)'));assert.ok(line.includes(mode==='fallback'?'"Sent Mail"':'"Special Sent"'));expectedLength=Number(line.match(/\{(\d+)\}/)[1]);staged={tag};push('+ Ready for literal\r\n')}
   else if(op==='LOGOUT')push('* BYE bye\r\n'+tag+' OK logout\r\n');
   else throw Error('Unexpected IMAP command '+op)
  }
 }});
 return {readable,writable,opened:Promise.resolve(),close(){if(!closed){closed=true;control.close()}}}
}
globalThis.pixelmailTestConnect=mockSocket;
async function testSend(variant,expectCopy,expectStatus='sent'){
 mode=variant;smtpMime='';appendMime='';sockets=[];writes=[];staged=null;
 const signed=(await (await post('/api/draft',{to:'recipient@example.test',subject:'Проверка',body:'body',files:[{name:'тест.txt',base64:'YWJj'}]},cookie)).json());
 const r=await post('/api/send',signed,cookie);assert.equal(r.status,200);
 const result=await r.json();assert.equal(result.status,expectStatus);
 assert.equal(result.sentCopy,expectCopy);
 if(expectStatus==='unknown'){assert.deepEqual(sockets,['smtp.mail.ru']);assert.equal(appendMime,'')}
 else {assert.equal(sockets.join(','),'smtp.mail.ru,imap.mail.ru');assert.ok(smtpMime.includes('Message-ID: '+result.messageId));assert.ok(smtpMime.includes('YWJj'));
  if(variant==='ok'||variant==='fallback'||variant==='appendFail')assert.equal(appendMime,smtpMime);
  else assert.equal(appendMime,'');
  if(!expectCopy)assert.match(result.warning,/Do not resend/)}
 const before=sockets.length;assert.equal((await post('/api/send',signed,cookie)).status,400);assert.equal(sockets.length,before)
}
await testSend('ok',true);
await testSend('fallback',true);
await testSend('existing',true);
await testSend('missing',false);
await testSend('appendFail',false);
await testSend('smtpFail',undefined,'unknown');
delete globalThis.pixelmailTestConnect;
console.log('6 mocked end-to-end send/Sent copy scenarios passed (original MIME, folder discovery, duplicate prevention, SMTP and APPEND failures)');
