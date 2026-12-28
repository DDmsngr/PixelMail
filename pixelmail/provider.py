"""Mail.ru IMAP/SMTP provider and deterministic offline test provider."""
from .core import *
import email
import logging
from email.utils import parsedate_to_datetime
LIST_RE=re.compile(rb'^\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$')
def stamp(s):
    try:return parsedate_to_datetime(s).timestamp()
    except Exception:return 0
def folder_row(line):
    m=LIST_RE.match(line)
    if not m:return None
    raw=m.group("name").decode("ascii","replace")
    if raw.startswith('"') and raw.endswith('"'):raw=re.sub(r'\\(.)',r'\1',raw[1:-1])
    flags=m.group("flags").decode("ascii","replace").split()
    if not raw or "\\Noselect" in flags:return None
    return {"id":raw,"name":utf7_decode(raw),"flags":flags}
class IMAPProvider:
    host="imap.mail.ru"; smtp_host="smtp.mail.ru"
    def __init__(self,address,password):
        self.address=address;self.password=password
    @contextmanager
    def connection(self):
        try:
            client=imaplib.IMAP4_SSL(self.host,993,ssl_context=ssl.create_default_context(),timeout=25)
            client.login(self.address,self.password)
        except (OSError,imaplib.IMAP4.error) as exc:raise MailError("Не удалось подключиться к IMAP. Проверьте пароль приложения и доступ к IMAP.") from None
        try:yield client
        except (OSError,imaplib.IMAP4.error) as exc:raise MailError("Ошибка связи с почтовым сервером.") from None
        finally:
            try:client.logout()
            except (OSError,imaplib.IMAP4.error):logging.getLogger(__name__).debug("IMAP disconnect not confirmed")
    def smtp(self):
        return smtplib.SMTP_SSL(self.smtp_host,465,timeout=30,context=ssl.create_default_context())
    def check(self):
        with self.connection() as c:
            if c.noop()[0]!="OK":raise MailError("IMAP не ответил.")
        try:
            with self.smtp() as s:s.login(self.address,self.password)
        except (OSError,smtplib.SMTPException):raise MailError("SMTP не принял пароль приложения.") from None
    @staticmethod
    def _folders(c):
        typ,data=c.list()
        if typ!="OK":raise MailError("Список папок недоступен.")
        result=[]
        for r in data or []:
            if isinstance(r,bytes):
                v=folder_row(r)
                if v:result.append(v)
        return result
    def folders(self):
        with self.connection() as c:return self._folders(c)
    @staticmethod
    def _select(c,folder,epoch=None):
        available=IMAPProvider._folders(c)
        if folder.lower()=="inbox":folder=next((x["id"] for x in available if x["id"].lower()=="inbox"),"INBOX")
        if folder not in {x["id"] for x in available} and folder!="INBOX":raise MailError("Папка не найдена.")
        typ,_=c.select(quote_imap(folder),readonly=True)
        if typ!="OK":raise MailError("Папка недоступна.")
        rsp=c.response("UIDVALIDITY")[1]
        current=rsp[0].decode("ascii") if rsp and isinstance(rsp[0],bytes) else ""
        if not current.isdigit():raise MailError("Сервер не сообщил идентификатор версии папки.")
        if epoch is not None and current!=epoch:raise MailError("Папка изменилась. Выполните поиск заново.")
        return current
    @staticmethod
    def _criteria(q):
        q=q.strip()
        if not q:return None
        # Treat query as data, never raw IMAP commands.
        match=re.fullmatch(r"(from|to|subject|body):(.+)",q,re.I)
        field=match.group(1).upper() if match else "TEXT"; term=match.group(2).strip() if match else q
        if not term or len(term)>300:raise MailError("Поисковый запрос слишком длинный или пустой.")
        return field.encode()+b" "+quote_imap(term).encode("utf-8")
    def list(self,aid,folder="INBOX",q="",limit=50):
        limit=max(1,min(100,int(limit)))
        with self.connection() as c:
            folders=self._folders(c) if folder=="*" else [{"id":folder}]
            rows=[];warnings=[]
            for f in folders:
                fd=f["id"]
                try:
                    epoch=self._select(c,fd)
                    criteria=self._criteria(q)
                    if criteria is None:typ,data=c.uid("SEARCH",None,"ALL")
                    else:
                        # UID SEARCH accepts bytes for Unicode literals in quoted parameter.
                        typ,data=c.uid("SEARCH","CHARSET","UTF-8",criteria)
                        if typ!="OK" and criteria.isascii():typ,data=c.uid("SEARCH",None,criteria)
                    if typ!="OK":warnings.append("Сервер не выполнил поиск в папке "+utf7_decode(fd));continue
                    ids=(data[0] or b"").split() if data else []
                    ids=ids[-limit:][::-1]
                    if not ids:continue
                    typ,data=c.uid("FETCH",b",".join(ids),"(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE MESSAGE-ID REPLY-TO)])")
                    if typ!="OK":warnings.append("Не получены заголовки: "+utf7_decode(fd));continue
                    for part in data:
                        if not isinstance(part,tuple):continue
                        hit=re.search(rb"\bUID (\d+)\b",part[0])
                        if not hit:continue
                        m=email.message_from_bytes(part[1],policy=policy.default)
                        rows.append({"account":aid,"folder":fd,"epoch":epoch,"uid":hit.group(1).decode(),"from":str(m.get("From","")),"to":str(m.get("To","")),"subject":str(m.get("Subject","")),"date":str(m.get("Date","")),"unread":b"\\Seen" not in part[0]})
                except (MailError,imaplib.IMAP4.error) as e:warnings.append("Поиск не подтверждён в папке "+utf7_decode(fd))
            return sorted(rows,key=lambda a:stamp(a["date"]),reverse=True)[:limit],warnings
    def raw(self,folder,epoch,uid):
        if not str(uid).isdigit():raise MailError("Некорректный UID.")
        with self.connection() as c:
            self._select(c,folder,epoch)
            t,d=c.uid("FETCH",str(uid),"(RFC822.SIZE)")
            if t!="OK":raise MailError("Письмо недоступно.")
            size=re.search(rb"RFC822.SIZE (\d+)",b" ".join(v for v in d if isinstance(v,bytes)))
            if not size:raise MailError("Не удалось проверить размер письма.")
            if int(size.group(1))>MAX_MAIL:raise MailError("Письмо больше установленного ограничения 40 МБ.")
            t,d=c.uid("FETCH",str(uid),"(BODY.PEEK[])")
            if t!="OK":raise MailError("Письмо недоступно.")
            rows=[p[1] for p in d if isinstance(p,tuple)]
            if not rows:raise MailError("Тело письма не получено.")
            return rows[0]
    def send(self,m):
        # SMTP errors after an attempt are never auto-retried.
        with self.smtp() as s:
            s.login(self.address,self.password)
            return s.send_message(m,from_addr=self.address,to_addrs=[a for _,a in getaddresses([str(m["To"])])])
    def save_sent(self,msg):
        # Search first; some providers automatically store a copy.
        with self.connection() as c:
            fs=self._folders(c)
            f=next((x for x in fs if "\\Sent" in x["flags"]),None) or next((x for x in fs if x["name"].lower() in {"sent","sent mail","отправленные","отправлено"}),None)
            if not f:return "SMTP принял письмо, но папка «Отправленные» не найдена."
            self._select(c,f["id"])
            t,d=c.uid("SEARCH",None,"HEADER","Message-ID",quote_imap(str(msg["Message-ID"])))
            if t=="OK" and d and d[0]:return None
            t,_=c.append(quote_imap(f["id"]),"\\Seen",None,msg.as_bytes(policy=policy.SMTP))
            if t!="OK":return "SMTP принял письмо; копия в «Отправленных» не подтверждена."
        return None

class DemoProvider:
    address="demo@bk.ru"
    def __init__(self):
        self.data={}
        for i,(sender,subj,body) in enumerate([
            ("cousin@example.test","Семейная летопись","Привет! Вот материал для семейной хроники."),
            ("editor@example.test","Подготовка видео","Нужны пять финальных клипов для публикации."),
            ("archive@example.test","Ответ архива","Список документов готов. Проверьте вложение."),
            ("client@example.test","Согласование счёта","Пожалуйста, проверьте сумму перед подтверждением.")],1):
            m=EmailMessage();m["From"]=sender;m["To"]=self.address;m["Reply-To"]=sender;m["Subject"]=subj;m["Date"]=f"Mon, 28 Dec 2026 10:0{i}:00 +0300";m["Message-ID"]=f"<demo-{i}@example.test>";m.set_content(body)
            if i==3:m.add_attachment(b"Demo file - no private data.",maintype="text",subtype="plain",filename="archive.txt")
            self.data[str(i)]=m.as_bytes()
    def folders(self):return [{"id":"INBOX","name":"Входящие","flags":[]},{"id":"Sent","name":"Отправленные","flags":["\\Sent"]}]
    def list(self,aid,folder="INBOX",q="",limit=50):
        rows=[]
        if folder not in ("INBOX","*"):return [],[]
        for uid,raw in self.data.items():
            parsed=parse_message(raw);field,term=("TEXT",q)
            if ":" in q and q.split(":",1)[0].lower() in {"from","to","subject","body"}:field,term=q.split(":",1)
            hay=parsed.get(field.lower()," ".join([parsed["from"],parsed["subject"],parsed["body"],parsed["to"]]))
            if term.casefold() not in hay.casefold():continue
            rows.append({**{k:parsed[k] for k in ("from","to","subject","date")},"account":aid,"folder":"INBOX","epoch":"1","uid":uid,"unread":uid in ("3","4")})
        return list(reversed(rows))[:limit],[]
    def raw(self,folder,epoch,uid):
        if folder!="INBOX" or epoch!="1" or uid not in self.data:raise MailError("Демонстрационное письмо не найдено.")
        return self.data[uid]
    def send(self,m):return {}
    def save_sent(self,m):return None

class Service:
    def __init__(self,store):self.store=store
    def accounts(self):return [{"id":"demo","address":"demo@bk.ru"}] if self.store.demo else self.store.accounts()
    def provider(self,aid):
        if self.store.demo:
            if aid!="demo":raise MailError("Только демонстрационная почта.")
            return DemoProvider()
        return IMAPProvider(*self.store.credentials(aid))
    def add_account(self,address,password):
        if self.store.demo:raise MailError("Демо не подключает реальные ящики.")
        address=email_address(address)
        if address.split("@")[1] not in MAIL_DOMAINS:raise MailError("Этот релиз поддерживает Почту Mail.")
        IMAPProvider(address,password).check()
        return self.store.add_account(address,password)
    def folders(self,aid):return self.provider(aid).folders()
    def search(self,aid,folder="*",query="",limit=50):
        p=self.provider(aid);rows,warnings=p.list(aid,folder,query,limit)
        self.store.record_envelopes(rows)
        if warnings and query and not rows:
            rows=self.store.local_search(aid,query,limit);warnings.append("Локальная выдача ограничена ранее загруженными заголовками.")
        return {"messages":rows,"warnings":warnings}
    def read(self,aid,folder,epoch,uid):return parse_message(self.provider(aid).raw(folder,epoch,uid))
    def attachment(self,aid,folder,epoch,uid,index):return extract_part(self.provider(aid).raw(folder,epoch,uid),index)
    def draft(self,aid,to,subject,body,attachments=(),reply=None):
        self.provider(aid) # confirm selected account exists
        mid=refs=None
        if reply is not None:
            original=self.read(aid,reply["folder"],reply["epoch"],reply["uid"])
            to=[a for _,a in getaddresses([original["reply_to"]])]
            if len(to)!=1:raise MailError("Неоднозначный Reply-To. Создайте новое письмо с точным адресом.")
            subject=original["subject"]
            if not subject.lower().startswith("re:"):subject="Re: "+subject
            mid=safe_header(original["message_id"]);refs=(original["references"]+" "+mid).strip() if mid else None
        return self.store.create_draft(aid,to,subject,body,attachments,mid,refs)
    def send(self,did,confirmation):
        # Resolve account before claiming. No SMTP call without a specific confirmed draft.
        candidate=self.store.draft(did)
        p=self.provider(candidate["account"])
        d=self.store.claim(did,confirmation);m=build_message(p.address,d)
        try:
            refused=p.send(m)
        except Exception:
            self.store.set_state(did,"unknown",str(m["Message-ID"]),"Не подтверждено сервером. Проверьте «Отправленные» перед любым повтором.")
            raise MailError("Результат SMTP не подтверждён. Автоповтор заблокирован.") from None
        if refused:
            self.store.set_state(did,"partial",str(m["Message-ID"]),"Некоторые получатели не приняты. Повтор заблокирован.")
            return self.store.draft(did)
        warning=None
        if not self.store.demo:
            try:warning=p.save_sent(m)
            except Exception:warning="SMTP принял письмо; папку «Отправленные» проверить не удалось."
        self.store.set_state(did,"demo_sent" if self.store.demo else "sent",str(m["Message-ID"]),warning)
        return self.store.draft(did)
