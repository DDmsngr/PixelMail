"""Local command line for PixelMail. Passwords never supplied as arguments."""
import argparse, getpass, json, os, sys
from pathlib import Path
from .core import Store, MailError, MAX_ATTACHMENT
from .provider import Service

def result(data): print(json.dumps(data,ensure_ascii=False,indent=2))
def main():
    parser=argparse.ArgumentParser(prog="pixelmail")
    parser.add_argument("--demo",action="store_true")
    sp=parser.add_subparsers(dest="command",required=True)
    s=sp.add_parser("serve");s.add_argument("--port",type=int,default=8765)
    sp.add_parser("accounts")
    s=sp.add_parser("setup");s.add_argument("address")
    s=sp.add_parser("folders");s.add_argument("account")
    s=sp.add_parser("search");s.add_argument("account");s.add_argument("query",nargs="?",default="");s.add_argument("--folder",default="*");s.add_argument("--limit",type=int,default=50)
    def ref(p):p.add_argument("account");p.add_argument("folder");p.add_argument("epoch");p.add_argument("uid")
    s=sp.add_parser("read");ref(s)
    s=sp.add_parser("download");ref(s);s.add_argument("index",type=int);s.add_argument("output")
    s=sp.add_parser("draft");s.add_argument("account");s.add_argument("--to",default="");s.add_argument("--subject",default="");s.add_argument("--body-file",required=True);s.add_argument("--attach",action="append",default=[]);s.add_argument("--reply-folder");s.add_argument("--reply-epoch");s.add_argument("--reply-uid")
    sp.add_parser("drafts");s=sp.add_parser("show");s.add_argument("draft")
    s=sp.add_parser("send");s.add_argument("draft");s.add_argument("--confirm",required=True,help="Exact confirmation shown by the reviewed draft")
    a=parser.parse_args();svc=Service(Store(demo=a.demo))
    try:
        if a.command=="serve":
            import uvicorn
            from .web import create_app
            uvicorn.run(create_app(svc.store),host="127.0.0.1",port=a.port,access_log=False)
        elif a.command=="accounts":result(svc.accounts())
        elif a.command=="setup":
            pw=getpass.getpass("Пароль внешнего приложения: ");result({"id":svc.add_account(a.address,pw)})
        elif a.command=="folders":result(svc.folders(a.account))
        elif a.command=="search":result(svc.search(a.account,a.folder,a.query,a.limit))
        elif a.command=="read":result(svc.read(a.account,a.folder,a.epoch,a.uid))
        elif a.command=="download":
            name,data=svc.attachment(a.account,a.folder,a.epoch,a.uid,a.index);p=Path(a.output)
            if p.exists():raise MailError("Файл назначения уже существует; выберите другое имя.")
            with p.open("xb") as f:f.write(data)
            result({"filename":name,"size":len(data),"path":str(p.resolve())})
        elif a.command=="draft":
            refs=(a.reply_folder,a.reply_epoch,a.reply_uid)
            if any(refs) and not all(refs):raise MailError("Для ответа нужны folder, epoch и uid.")
            reply=dict(zip(["folder","epoch","uid"],refs)) if all(refs) else None
            paths=[Path(p) for p in a.attach]
            if sum(p.stat().st_size for p in paths)>MAX_ATTACHMENT:raise MailError("Вложения ограничены 20 МБ.")
            result(svc.draft(a.account,a.to,a.subject,Path(a.body_file).read_text(encoding="utf-8-sig"),[(p.name,p.read_bytes()) for p in paths],reply))
        elif a.command=="drafts":result(svc.store.drafts())
        elif a.command=="show":result(svc.store.draft(a.draft))
        elif a.command=="send":result(svc.send(a.draft,a.confirm))
    except (MailError,OSError) as exc:
        print(json.dumps({"error":str(exc)},ensure_ascii=False),file=sys.stderr);sys.exit(1)
if __name__=="__main__":main()
