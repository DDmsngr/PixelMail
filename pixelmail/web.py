"""Loopback-only interface; no remote code, tracking pixels or HTML email rendering."""
from __future__ import annotations
from pathlib import Path
import secrets, json
from urllib.parse import quote
from fastapi import FastAPI, Request, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from .core import Store, MailError, MAX_ATTACHMENT
from .provider import Service

HERE=Path(__file__).parent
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
            if not secrets.compare_digest(request.headers.get("x-pixelmail-token",""),token):return JSONResponse({"error":"Сессия истекла. Обновите страницу."},403)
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
        data=await request.json();aid=svc.add_account(data["address"],data["password"]);return {"id":aid}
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
        reply=json.loads(form["reply"]) if form.get("reply") else None
        return svc.draft(str(form.get("account","")),str(form.get("to","")),str(form.get("subject","")),str(form.get("body","")),files,reply)
    @app.post("/api/send")
    async def send(request:Request):
        data=await request.json()
        return svc.send(data["draft"],data["confirmation"])
    return app
