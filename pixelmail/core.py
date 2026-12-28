"""PixelMail 0.1: provider-neutral local mail operations, strict TLS and DPAPI."""
from __future__ import annotations
import base64, ctypes, email, hashlib, imaplib, json, os, re, secrets, smtplib, sqlite3, ssl, threading, uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.utils import getaddresses, formatdate, make_msgid, parseaddr
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

MAIL_DOMAINS = {"mail.ru","bk.ru","inbox.ru","list.ru","internet.ru"}
MAX_ATTACHMENT=20*1024*1024
MAX_MAIL=40*1024*1024
class MailError(Exception): pass
def now(): return datetime.now(timezone.utc).isoformat()
def email_address(addr):
    if not isinstance(addr,str) or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",addr):
        raise MailError("Некорректный адрес.")
    return addr.lower()
def safe_header(s,limit=998):
    s=str(s or "").strip()
    if any(c in s for c in "\r\n\0") or len(s)>limit: raise MailError("Недопустимый заголовок письма.")
    return s
def normalize_recipients(text):
    if isinstance(text,list): text=", ".join(text)
    if any(c in text for c in "\r\n\0"): raise MailError("Некорректный список адресов.")
    out=[]
    for _,a in getaddresses([text]):
        a=email_address(a)
        if a not in out: out.append(a)
    if not 1<=len(out)<=10: raise MailError("Укажите от 1 до 10 адресатов.")
    return out
def safe_filename(name):
    name=re.sub(r'[\x00-\x1f<>:"/\\|?*]',"_",str(name or "attachment")).strip(" .")
    return name[:160] or "attachment"
def quote_imap(s):
    if not isinstance(s,str) or any(c in s for c in "\r\n\0"): raise MailError("Недопустимый IMAP параметр.")
    return '"'+s.replace("\\","\\\\").replace('"','\\"')+'"'
def utf7_decode(s):
    def sub(m):
        v=m.group(1)
        if not v:return "&"
        try:
            raw=base64.b64decode(v.replace(",","/")+"="*((-len(v))%4))
            return raw.decode("utf-16be")
        except Exception:return m.group(0)
    return re.sub(r"&([^&-]*)-",sub,s)
class Blob(ctypes.Structure):
    _fields_=[("cbData",ctypes.c_ulong),("pbData",ctypes.POINTER(ctypes.c_ubyte))]
def dpapi(data:bytes, decrypt=False)->bytes:
    if os.name!="nt": raise MailError("Защищённое хранилище этой версии поддерживает Windows.")
    buffer=(ctypes.c_ubyte*len(data)).from_buffer_copy(data)
    inb=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte))); out=Blob()
    crypt=ctypes.windll.crypt32; kernel=ctypes.windll.kernel32
    if decrypt:
        ok=crypt.CryptUnprotectData(ctypes.byref(inb),None,None,None,None,1,ctypes.byref(out))
    else:
        ok=crypt.CryptProtectData(ctypes.byref(inb),"PixelMail mail credential",None,None,None,1,ctypes.byref(out))
    if not ok: raise MailError("Не удалось открыть защищённое хранилище Windows.")
    try:return ctypes.string_at(out.pbData,out.cbData)
    finally: kernel.LocalFree(out.pbData)

class Store:
    def __init__(self, path=None, demo=False):
        root=Path(os.environ.get("LOCALAPPDATA",Path.home()))/"PixelMail"
        self.path=Path(path or root/("demo.sqlite3" if demo else "mail.sqlite3"))
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.demo=demo
        with self.db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, address TEXT UNIQUE NOT NULL, secret BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, account TEXT NOT NULL, recipients TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, reply_mid TEXT, refs TEXT, status TEXT NOT NULL, created TEXT NOT NULL, sent_id TEXT, warning TEXT);
            CREATE TABLE IF NOT EXISTS attachments (draft TEXT NOT NULL REFERENCES drafts(id), ordinal INTEGER, name TEXT NOT NULL, data BLOB NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(draft,ordinal));
            CREATE TABLE IF NOT EXISTS audit (time TEXT, operation TEXT, draft TEXT, state TEXT);
            CREATE TABLE IF NOT EXISTS envelopes (account TEXT, folder TEXT, epoch TEXT, uid TEXT, sender TEXT, subject TEXT, date TEXT, recipient TEXT, PRIMARY KEY(account,folder,epoch,uid));
            """)
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row;c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c;c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()
    def accounts(self):
        with self.db() as c:return [dict(r) for r in c.execute("SELECT id,address FROM accounts ORDER BY address")]
    def add_account(self,address,password):
        address=email_address(address)
        if address.split("@")[1] not in MAIL_DOMAINS:raise MailError("Первый релиз поддерживает домены Почты Mail.")
        if not password or len(password)>256:raise MailError("Введите пароль внешнего приложения.")
        secret=dpapi(password.encode("utf-8"))
        with self.db() as c:
            row=c.execute("SELECT id FROM accounts WHERE address=?",(address,)).fetchone()
            aid=row["id"] if row else uuid.uuid4().hex
            c.execute("INSERT INTO accounts VALUES (?,?,?) ON CONFLICT(address) DO UPDATE SET secret=excluded.secret",(aid,address,secret))
        return aid
    def credentials(self,aid):
        with self.db() as c:r=c.execute("SELECT * FROM accounts WHERE id=?",(aid,)).fetchone()
        if not r:raise MailError("Почтовый ящик не подключён.")
        return r["address"],dpapi(r["secret"],True).decode("utf-8")
    def record_envelopes(self,rows):
        if not rows:return
        with self.db() as c:
            c.executemany("INSERT OR REPLACE INTO envelopes VALUES (?,?,?,?,?,?,?,?)",[(r["account"],r["folder"],r["epoch"],r["uid"],r["from"],r["subject"],r["date"],r["to"]) for r in rows])
    def local_search(self,aid,q,limit=50):
        # Local index contains cached headers only; caller explicitly labels limited coverage.
        with self.db() as c:
            return [dict(r) for r in c.execute("SELECT account,folder,epoch,uid,sender AS 'from',subject,date,recipient as 'to' FROM envelopes WHERE account=? AND (sender LIKE ? OR subject LIKE ? OR recipient LIKE ?) ORDER BY date DESC LIMIT ?",(aid,*([f"%{q}%"]*3),limit))]
    def create_draft(self,account,recipients,subject,body,attachments=(),reply_mid=None,refs=None):
        recipients=normalize_recipients(recipients);subject=safe_header(subject)
        if len(body)>500000:raise MailError("Текст письма слишком большой.")
        reply_mid=safe_header(reply_mid) if reply_mid else None
        refs=safe_header(refs,4000) if refs else None
        files=list(attachments)
        if len(files)>10 or sum(len(data) for _,data in files)>MAX_ATTACHMENT:raise MailError("Вложения ограничены суммарно 20 МБ.")
        did=uuid.uuid4().hex
        with self.db() as c:
            c.execute("INSERT INTO drafts VALUES (?,?,?,?,?,?,?,?,?,?,?)",(did,account,json.dumps(recipients),subject,body,reply_mid,refs,"draft",now(),None,None))
            for i,(name,data) in enumerate(files):c.execute("INSERT INTO attachments VALUES (?,?,?,?,?)",(did,i,safe_filename(name),data,hashlib.sha256(data).hexdigest()))
            c.execute("INSERT INTO audit VALUES (?,?,?,?)",(now(),"create_draft",did,"draft"))
        return self.draft(did)
    def drafts(self):
        with self.db() as c:return [self.draft(r[0]) for r in c.execute("SELECT id FROM drafts ORDER BY created DESC LIMIT 100").fetchall()]
    def draft(self,did,include_data=False):
        with self.db() as c:
            r=c.execute("SELECT * FROM drafts WHERE id=?",(did,)).fetchone()
            if not r:raise MailError("Черновик не найден.")
            d=dict(r);d["recipients"]=json.loads(d["recipients"])
            if include_data:
                rows=c.execute("SELECT ordinal,name,digest,length(data) AS size,data FROM attachments WHERE draft=? ORDER BY ordinal",(did,))
            else:
                rows=c.execute("SELECT ordinal,name,digest,length(data) AS size FROM attachments WHERE draft=? ORDER BY ordinal",(did,))
            d["attachments"]=[dict(v) for v in rows]
        token_data={k:d[k] for k in ("id","account","recipients","subject","body","reply_mid","refs")}
        token_data["attachments"]=[{"name":a["name"],"digest":a["digest"]} for a in d["attachments"]]
        d["confirmation"]=hashlib.sha256(json.dumps(token_data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:20]
        return d
    def claim(self,did,confirmation):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            d=self.draft(did,True)
            if d["status"]!="draft":raise MailError("Черновик уже обработан. Повторная отправка запрещена.")
            if not secrets.compare_digest(d["confirmation"],confirmation):raise MailError("Подтверждение не соответствует содержимому черновика.")
            c.execute("UPDATE drafts SET status='sending' WHERE id=?",(did,))
            c.execute("INSERT INTO audit VALUES (?,?,?,?)",(now(),"send",did,"sending"))
        return d
    def set_state(self,did,state,msgid=None,warning=None):
        with self.db() as c:
            c.execute("UPDATE drafts SET status=?,sent_id=?,warning=? WHERE id=?",(state,msgid,warning,did))
            c.execute("INSERT INTO audit VALUES (?,?,?,?)",(now(),"send",did,state))

class TextHTML(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.hidden=0;self.chunks=[]
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style","head"}:self.hidden+=1
        elif tag in {"p","div","br","li","tr","blockquote","h1","h2","h3"}:self.chunks.append("\n")
    def handle_endtag(self,tag):
        if tag in {"script","style","head"}:self.hidden=max(0,self.hidden-1)
        elif tag in {"p","div","li","tr"}:self.chunks.append("\n")
    def handle_data(self,data):
        if not self.hidden:self.chunks.append(data)
def body_text(msg):
    part=msg.get_body(preferencelist=("plain","html"))
    if not part:return ""
    try:s=part.get_content()
    except Exception:s=(part.get_payload(decode=True) or b"").decode("utf-8","replace")
    if part.get_content_type()=="text/html":
        parser=TextHTML();parser.feed(s);s="".join(parser.chunks)
    return s[:500000]
def parse_message(raw):
    m=email.message_from_bytes(raw,policy=policy.default)
    attachments=[]
    for i,part in enumerate(m.iter_attachments()):
        data=part.get_payload(decode=True)
        if data is None:continue
        attachments.append({"index":i,"name":safe_filename(part.get_filename()),"size":len(data),"type":part.get_content_type()})
    return {"from":str(m.get("From","")),"to":str(m.get("To","")),"subject":str(m.get("Subject","")),"date":str(m.get("Date","")),"message_id":str(m.get("Message-ID","")),"reply_to":str(m.get("Reply-To",m.get("From",""))),"references":str(m.get("References","")),"body":body_text(m),"attachments":attachments}
def extract_part(raw,i):
    m=email.message_from_bytes(raw,policy=policy.default)
    parts=list(m.iter_attachments())
    if not 0<=i<len(parts):raise MailError("Вложение не найдено.")
    data=parts[i].get_payload(decode=True)
    if data is None or len(data)>MAX_MAIL:raise MailError("Вложение не поддерживается.")
    return safe_filename(parts[i].get_filename()),data
def build_message(address,d):
    m=EmailMessage(policy=policy.SMTP);m["From"]=email_address(address);m["To"]=", ".join(d["recipients"]);m["Subject"]=safe_header(d["subject"]);m["Date"]=formatdate(localtime=True);m["Message-ID"]=make_msgid(idstring="pixelmail",domain=address.split("@")[1])
    if d["reply_mid"]:m["In-Reply-To"]=d["reply_mid"];m["References"]=d["refs"] or d["reply_mid"]
    m.set_content(d["body"])
    import mimetypes
    for a in d["attachments"]:
        mt=(mimetypes.guess_type(a["name"])[0] or "application/octet-stream").split("/")
        m.add_attachment(a["data"],maintype=mt[0],subtype=mt[1],filename=a["name"])
    return m
