"use strict";
const t=PixelI18n.t; PixelI18n.apply(document);
const $=id=>document.getElementById(id);
const token=document.querySelector('meta[name="pixelmail-token"]').content;
let accounts=[], account="", folder="INBOX", active=null, reply=null, demo=false, generation=0;
function element(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e}
function clear(e){e.replaceChildren()}
let toastTimer;
function notify(s){$("toast").textContent=s;$("toast").classList.remove("hidden");clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").classList.add("hidden"),6500)}
async function api(path,opts={}){
 const response=await fetch("/api/"+path,{...opts,headers:{"X-PixelMail-Token":token,...opts.headers}});
 if(!response.ok){let msg=t("Ошибка")+" "+response.status;try{msg=(await response.json()).error||msg}catch{}throw Error(msg)}
 return response;
}
async function json(path,opts){return (await api(path,opts)).json()}
function params(o){return new URLSearchParams(o).toString()} function reference(m){return {account:m.account,folder:m.folder,epoch:m.epoch,uid:m.uid}}
function btn(text,fn,cls){const b=element("button",text,cls);b.type="button";b.onclick=()=>Promise.resolve(fn()).catch(e=>notify(e.message));return b}
function title(text){$("listtitle").textContent=text}
function warning(w){$("warnings").classList.toggle("hidden",!w.length);$("warnings").textContent=w.join("\n")}
async function init(){
 const st=await json("status");demo=st.demo;accounts=st.accounts;$("mode").textContent=demo?t("ДЕМО · без настоящих писем"):t("ЛОКАЛЬНЫЙ · 127.0.0.1");$("add").disabled=demo;
 const select=$("accounts");clear(select);
 for(const a of accounts){const option=element("option",a.address);option.value=a.id;select.append(option)}
 if(accounts.length){account=accounts.find(a=>a.id===account)?.id||accounts[0].id;select.value=account;await loadFolders()}
 else {account="";select.append(element("option",t("Нет подключённых ящиков")));clear($("folders"))}
 $("compose").disabled=!account;
}
async function loadFolders(){
 clear($("folders"));const rows=await json("folders?"+params({account}));
 const all=btn(t("Все папки"),()=>{folder="*";loadMessages("")},"folder");all.dataset.folder="*";$("folders").append(all);
 for(const f of rows){const b=btn(f.name==="INBOX"?t("Входящие"):t(f.name),()=>{folder=f.id;loadMessages("")},"folder");b.dataset.folder=f.id;$("folders").append(b)}
 folder=rows.find(f=>f.id.toLowerCase()==="inbox")?.id||rows[0]?.id||"INBOX";await loadMessages("");
}
async function loadMessages(q){
 if(!account)return;const ticket=++generation;active=null;$("query").value=q;title(q?t("Поиск по почте"):folder==="*"?t("Все папки"):(t("Папка")+" ")+folder);
 document.querySelectorAll(".folder").forEach(e=>e.classList.toggle("active",e.dataset.folder===folder));
 const pane=$("messages");pane.className="";pane.replaceChildren(element("div",t("Загрузка…"),"empty"));warning([]);
 try{const r=await json("messages?"+params({account,folder,q}));if(ticket!==generation)return;clear(pane);warning(r.warnings);
 if(!r.messages.length){pane.append(element("div",t("Писем не найдено"),"empty"));return}
 for(const m of r.messages){const row=btn("",()=>openMail(m,row),"row");row.append(element("div",m.from||t("Неизвестный отправитель"),"name"+(m.unread?" unread":"")),element("div",m.subject||t("(без темы)"),"subject"),element("small",m.date||""));pane.append(row)}
 }catch(e){if(ticket===generation){pane.replaceChildren(element("div",e.message,"empty"));notify(e.message)}}
}
async function openMail(m,row){
 active=m;document.querySelectorAll(".row").forEach(r=>r.classList.toggle("active",r===row));const ticket=++generation;
 const panel=$("reader");panel.replaceChildren(element("div",t("Загрузка письма…"),"empty"));
 const msg=await json("read?"+params(reference(m)));if(ticket!==generation)return;
 clear(panel);panel.append(element("h1",msg.subject||t("(без темы)")),element("div",(t("От:").trim()+" ")+msg.from,"meta"),element("div",(t("Кому:").trim()+" ")+msg.to,"meta"),element("div",msg.date,"meta"));
 const actions=element("div",undefined,"bar");actions.append(btn(t("↩ Ответить"),()=>compose(msg,m),"primary"));panel.append(actions);
 if(msg.attachments.length){const attachments=element("div",undefined,"attachments");for(const a of msg.attachments){
 const b=btn(a.name+" · "+Math.ceil(a.size/1024)+" "+t("КБ"),async()=>{const r=await api("attachment?"+params({...reference(m),index:a.index}));const blob=await r.blob();const url=URL.createObjectURL(blob);const link=element("a");link.href=url;link.download=a.name;link.click();setTimeout(()=>URL.revokeObjectURL(url),2000)},"attachment");attachments.append(b)}panel.append(attachments)}
 panel.append(element("div",msg.body||t("(пустое письмо)"),"body"));
}
function compose(msg,ref){
 if(!account)return;reply=ref?{folder:ref.folder,epoch:ref.epoch,uid:ref.uid}:null;
 $("composetitle").textContent=reply?t("Ответ на письмо"):t("Новое письмо");
 $("to").value=msg?.reply_to||"";$("to").readOnly=!!reply;$("subject").readOnly=!!reply;
 $("subject").value=msg?(/^re:/i.test(msg.subject)?msg.subject:"Re: "+msg.subject):"";$("body").value="";$("files").value="";$("composer").showModal();$("body").focus();
}
async function listDrafts(){
 ++generation;const p=$("messages");p.className="";clear(p);warning([]);title(t("Черновики и исходящие"));
 const rows=await json("drafts");if(!rows.length){p.append(element("div",t("Черновиков пока нет."),"empty"));return}
 for(const d of rows){const r=btn("",()=>renderDraft(d),"row");r.append(element("div",d.recipients.join(", "),"name"),element("div",d.subject||t("(без темы)"),"subject"),element("small",d.status+" · "+d.created.slice(0,16).replace("T"," ")));p.append(r)}
}
const statuses={draft:t("Черновик — не отправлен"),sent:t("Отправлено (SMTP принял)"),demo_sent:t("Демо: симуляция отправки"),sending:t("Отправка начата; не повторять"),unknown:t("Не подтверждено; проверить «Отправленные»"),partial:t("Приняты не все получатели; не повторять")};
function renderDraft(d){
 const p=$("reader");clear(p);p.append(element("h1",d.subject||t("(без темы)")),element("div",(t("Кому:").trim()+" ")+d.recipients.join(", "),"meta"),element("div",(t("От:").trim()+" ")+(accounts.find(a=>a.id===d.account)?.address||d.account),"meta"),element("div",statuses[d.status]||d.status,"notice"));
 if(d.warning)p.append(element("div",d.warning,"notice"));
 if(d.attachments.length){const a=element("div",undefined,"attachments");for(const f of d.attachments)a.append(element("span",f.name+" · "+Math.ceil(f.size/1024)+" "+t("КБ"),"attachment"));p.append(a)}
 p.append(element("div",d.body,"body"));
 if(d.status==="draft"){
 const bar=element("div",undefined,"bar");const send=btn(demo?t("Имитация отправки"):t("Подтвердить отправку"),async()=>{
 if(!window.confirm((demo?t("ДЕМО. Симулировать отправку?"):t("Отправить именно этот черновик?"))+"\nКому: "+d.recipients.join(", ")+"\nТема: "+d.subject+"\nВложения: "+d.attachments.map(x=>x.name).join(", ")))return;
 send.disabled=true;try{const result=await json("send",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({draft:d.id,confirmation:d.confirmation})});renderDraft(result);notify(statuses[result.status])}catch(e){notify(e.message);renderDraft(await json("draft/"+d.id))}
 },"primary");bar.append(send);p.append(bar)}
}
$("accounts").onchange=()=>{account=$("accounts").value;loadFolders().catch(e=>notify(e.message))};
$("add").onclick=()=>$("setup").showModal();$("compose").onclick=()=>compose();
$("drafts").onclick=()=>listDrafts().catch(e=>notify(e.message));
$("searchform").onsubmit=e=>{e.preventDefault();if(!account)return;folder="*";loadMessages($("query").value)};
document.querySelectorAll(".cancel").forEach(b=>b.onclick=()=>{b.closest("dialog").close();if(b.closest("dialog").id==="setup")$("password").value=""});
$("setupform").onsubmit=async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;
 try{await json("account",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({address:$("address").value,password:$("password").value})});$("password").value="";$("setup").close();notify(t("Почта подключена!"));await init()}catch(ex){notify(ex.message)}finally{$("password").value="";button.disabled=false}};
$("composeform").onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;
 try{const fd=new FormData();for(const k of ["to","subject","body"])fd.append(k,$(k).value);fd.append("account",account);if(reply)fd.append("reply",JSON.stringify(reply));for(const f of $("files").files)fd.append("files",f);const d=await json("draft",{method:"POST",body:fd});$("composer").close();await listDrafts();renderDraft(d);notify(t("Черновик сохранён, письмо не отправлено."))}catch(ex){notify(ex.message)}finally{b.disabled=false}};
init().catch(e=>notify(e.message));
