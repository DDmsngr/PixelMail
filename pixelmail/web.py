"""Loopback-only interface; no remote code, tracking pixels or HTML email rendering."""
from __future__ import annotations
from pathlib import Path
import secrets, json
from urllib.parse import quote
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from .core import Store, MailError, MAX_ATTACHMENT
from .provider import Service

HERE=Path(__file__).parent
REQUEST_LIMIT=MAX_ATTACHMENT+1024*1024

class BoundedBody:
    """Bound even chunked authenticated API uploads before form/JSON parsing."""
    def __init__(self, app, token):
        self.app=app
        self.token=token.encode("ascii")
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"]!="POST" or not scope["path"].startswith("/api/"):
            return await self.app(scope,receive,send)
        headers=dict(scope.get("headers",[]))
        if not secrets.compare_digest(headers.get(b"x-pixelmail-token",b""),self.token):
            return await self.app(scope,receive,send)
        try:
            declared=int(headers.get(b"content-length",b"0"))
            if declared<0: raise ValueError()
        except ValueError:
            return await JSONResponse({"error":"Некорректный запрос."},400)(scope,receive,send)
        if declared>REQUEST_LIMIT:
            return await JSONResponse({"error":"Вложения превышают ограничение."},413)(scope,receive,send)
        parts=[]; total=0
        while True:
            event=await receive()
            if event["type"]=="http.disconnect": return
            body=event.get("body",b""); total+=len(body)
            if total>REQUEST_LIMIT:
                return await JSONResponse({"error":"Вложения превышают ограничение."},413)(scope,receive,send)
            parts.append(body)
            if not event.get("more_body",False): break
        data=b"".join(parts)
        first=True
        async def replay():
            nonlocal first
            if first:
                first=False
                return {"type":"http.request","body":data,"more_body":False}
            return await receive()
        return await self.app(scope,replay,send)

async def json_fields(request,required):
    try:
        data=await request.json()
        if not isinstance(data,dict) or any(not isinstance(data.get(k),str) for k in required):
            raise ValueError()
        return data
    except (ValueError,TypeError):
        raise MailError("Некорректный запрос.") from None

def create_app(store=None,demo=False):
    svc=Service(store or Store(demo=demo));token=secrets.token_urlsafe(32)
    app=FastAPI(title="PixelMail",docs_url=None,redoc_url=None,openapi_url=None)
    app.state.token=token;app.state.service=svc
    @app.middleware("http")
    async def guard(request,call_next):
        host=request.headers.get("host","").lower().split(":")[0]
        if host not in ("127.0.0.1","localhost"):return JSONResponse({"error":"Только localhost."},403)
        if request.headers.get("sec-fetch-site")=="cross-site":return JSONResponse({"error":"Внешний запрос запрещён."},403)
        if request.url.path.startswith("/api/"):
            if not secrets.compare_digest(request.headers.get("x-pixelmail-token","").encode("utf-8"),token.encode("ascii")):return JSONResponse({"error":"Сессия истекла. Обновите страницу."},403)
            origin=request.headers.get("origin")
            if origin and origin not in ("http://"+request.headers.get("host",""),"https://"+request.headers.get("host","")):return JSONResponse({"error":"Неверный источник запроса."},403)
            try:
                if int(request.headers.get("content-length","0"))>MAX_ATTACHMENT+1024*1024:return JSONResponse({"error":"Вложения превышают 20 МБ."},413)
            except ValueError:return JSONResponse({"error":"Некорректный запрос."},400)
        response=await call_next(request)
        response.headers.update({"Cache-Control":"no-store","X-Frame-Options":"DENY","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response
    @app.exception_handler(MailError)
    def mail_error(request,exc):return JSONResponse({"error":str(exc)},400)
    @app.get("/")
    def index():return HTMLResponse((HERE/"index.html").read_text(encoding="utf-8-sig").replace("__TOKEN__",token))
    @app.get("/i18n.js")
    def locale_js():return Response((HERE/"i18n.js").read_text(encoding="utf-8-sig"),media_type="application/javascript")
    @app.get("/app.js")
    def js():return Response((HERE/"app.js").read_text(encoding="utf-8-sig"),media_type="application/javascript")
    @app.get("/api/status")
    def status():return {"demo":svc.store.demo,"accounts":svc.accounts()}
    @app.post("/api/account")
    async def account(request:Request):
        data=await json_fields(request,("address","password"));aid=svc.add_account(data["address"],data["password"]);return {"id":aid}
    @app.get("/api/folders")
    def folders(account:str):return svc.folders(account)
    @app.get("/api/messages")
    def messages(account:str,folder:str="INBOX",q:str="",limit:int=50):return svc.search(account,folder,q,limit)
    @app.get("/api/read")
    def read(account:str,folder:str,epoch:str,uid:str):return svc.read(account,folder,epoch,uid)
    @app.get("/api/attachment")
    def attachment(account:str,folder:str,epoch:str,uid:str,index:int):
        name,data=svc.attachment(account,folder,epoch,uid,index)
        return Response(data,media_type="application/octet-stream",headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(name)})
    @app.get("/api/drafts")
    def drafts():return svc.store.drafts()
    @app.get("/api/draft/{did}")
    def draft(did:str):return svc.store.draft(did)
    @app.post("/api/draft")
    async def create_draft(request:Request):
        form=await request.form(max_files=10,max_fields=12);files=[];total=0
        for f in form.getlist("files"):
            if not getattr(f,"filename",None):continue
            data=await f.read(MAX_ATTACHMENT+1);total+=len(data)
            if total>MAX_ATTACHMENT:raise MailError("Вложения ограничены суммарно 20 МБ.")
            files.append((f.filename,data))
        try:
            reply=json.loads(form["reply"]) if form.get("reply") else None
            if reply is not None and (not isinstance(reply,dict) or any(not isinstance(reply.get(k),str) for k in ("folder","epoch","uid"))):
                raise ValueError()
        except (ValueError,TypeError):
            raise MailError("Некорректный ответ на письмо.") from None
        return svc.draft(str(form.get("account","")),str(form.get("to","")),str(form.get("subject","")),str(form.get("body","")),files,reply)
    @app.post("/api/send")
    async def send(request:Request):
        data=await json_fields(request,("draft","confirmation"))
        return svc.send(data["draft"],data["confirmation"])
    app.add_middleware(BoundedBody, token=token)
    return app
