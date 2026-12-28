import email, json, os, sqlite3
import pytest
from fastapi.testclient import TestClient
from pixelmail.core import *
from pixelmail.provider import *
from pixelmail.web import create_app

@pytest.fixture
def svc(tmp_path):return Service(Store(tmp_path/"test.sqlite",demo=True))

def test_demo_search(svc):
    r=svc.search("demo","*","архив")
    assert len(r["messages"])==1 and "архив" in r["messages"][0]["subject"].lower()
    row=r["messages"][0]
    m=svc.read("demo",row["folder"],row["epoch"],row["uid"])
    assert m["attachments"][0]["name"]=="archive.txt"
    assert svc.attachment("demo",row["folder"],row["epoch"],row["uid"],0)[1].startswith(b"Demo file")
    assert svc.search("demo","*","from:archive@example.test")["messages"]

def test_reply_attachment_and_thread(svc):
    d=svc.draft("demo","wrong@example.test","wrong","Пап, книга во вложении.",[("book.pdf",b"%PDF-1.7 fixture")],{"folder":"INBOX","epoch":"1","uid":"1"})
    assert d["recipients"]==["cousin@example.test"] and d["subject"]=="Re: Семейная летопись"
    assert d["reply_mid"]=="<demo-1@example.test>"
    msg=build_message("demo@bk.ru",svc.store.draft(d["id"],True))
    assert str(msg["In-Reply-To"])=="<demo-1@example.test>"
    assert str(msg["References"])=="<demo-1@example.test>"
    mime=email.message_from_bytes(msg.as_bytes(),policy=policy.default)
    assert mime.get_body(preferencelist=("plain",)).get_content().startswith("Пап,")
    a=list(mime.iter_attachments())[0]
    assert a.get_filename()=="book.pdf" and a.get_payload(decode=True)==b"%PDF-1.7 fixture"

def test_no_send_without_exact_confirmation(svc):
    d=svc.draft("demo","person@example.test","Subject","Body")
    with pytest.raises(MailError):svc.send(d["id"],"invalid")
    assert svc.store.draft(d["id"])["status"]=="draft"
    res=svc.send(d["id"],d["confirmation"])
    assert res["status"]=="demo_sent" and res["sent_id"]
    with pytest.raises(MailError):svc.send(d["id"],d["confirmation"])

def test_uncertain_smtp_does_not_retry(svc,monkeypatch):
    d=svc.draft("demo","person@example.test","Subject","Body")
    def fail(*a):raise OSError("test failure")
    monkeypatch.setattr(DemoProvider,"send",fail)
    with pytest.raises(MailError):svc.send(d["id"],d["confirmation"])
    assert svc.store.draft(d["id"])["status"]=="unknown"
    with pytest.raises(MailError):svc.send(d["id"],d["confirmation"])

def test_input_limits(svc):
    for bad in ["person@example.test\nBcc: other@example.test","bad-address"]:
        with pytest.raises(MailError):svc.draft("demo",bad,"s","b")
    with pytest.raises(MailError):svc.draft("demo","person@example.test","a\r\nBcc: x","b")
    with pytest.raises(MailError):svc.draft("demo","person@example.test","s","b", [("big.bin",b"x"*(MAX_ATTACHMENT+1))])
    assert safe_filename("../bad/name.pdf")=="_bad_name.pdf"

def test_safe_mail_html():
    m=EmailMessage();m["From"]="sender@example.test";m["To"]="owner@example.test";m["Subject"]="subject"
    m.set_content('<html><head><style>.x{}</style></head><body><p>Visible</p><script>hidden_payload!</script><img src="https://tracking.example/test"></body></html>',subtype="html")
    m=parse_message(m.as_bytes())
    assert "Visible" in m["body"] and "hidden_payload" not in m["body"] and "tracking" not in m["body"]

def test_http_security_and_flow(svc):
    app=create_app(svc.store);c=TestClient(app,base_url="http://127.0.0.1:8765")
    assert c.get("/").status_code==200
    assert "PixelMail" in c.get("/").text
    assert c.get("/api/status").status_code==403
    h={"X-PixelMail-Token":app.state.token}
    assert c.get("/api/status",headers=h).json()["demo"]
    assert c.get("/api/status",headers={**h,"Origin":"http://evil.example"}).status_code==403
    assert c.get("/api/status",headers={**h,"Host":"evil.example"}).status_code==403
    row=c.get("/api/messages",params={"account":"demo","folder":"*","q":"архив"},headers=h).json()["messages"][0]
    args={k:row[k] for k in ("account","folder","epoch","uid")}
    assert c.get("/api/read",params=args,headers=h).json()["attachments"]
    att=c.get("/api/attachment",params={**args,"index":0},headers=h)
    assert att.status_code==200 and att.headers["Content-Disposition"].startswith("attachment")
    d=c.post("/api/draft",data={"account":"demo","to":"person@example.test","subject":"Gift","body":"Test"},files=[("files",("gift.pdf",b"%PDF-1.7 demo","application/pdf"))],headers=h)
    assert d.status_code==200,d.text
    d=d.json()
    assert c.post("/api/send",json={"draft":d["id"],"confirmation":"wrong"},headers=h).status_code==400
    assert c.post("/api/send",json={"draft":d["id"],"confirmation":d["confirmation"]},headers=h).json()["status"]=="demo_sent"

def test_dpapi_data_is_not_plaintext():
    if os.name!="nt":pytest.skip("Windows only")
    password=b"NOT-REAL-credential-test-"+os.urandom(8)
    protected=dpapi(password)
    assert protected!=password and password not in protected
    assert dpapi(protected,True)==password

def test_mail_folders():
    assert folder_row(b'(\\HasNoChildren \\Sent) "/" "Sent"')["id"]=="Sent"
    assert folder_row(b'(\\Noselect) "/" "Parent"') is None
    assert IMAPProvider._criteria("from:a@example.test")==b'FROM "a@example.test"'
    with pytest.raises(MailError):IMAPProvider._criteria("line\nBAD")

def test_actual_imap_provider_read_mock(monkeypatch):
    class Fake:
        def list(self):return "OK",[b'(\\HasNoChildren) "/" "INBOX"']
        def select(self,name,readonly=False):
            assert name=='"INBOX"' and readonly
            return "OK",[b"1"]
        def response(self,name):return "UIDVALIDITY",[b"44"]
        def uid(self,cmd,*args):
            if cmd=="SEARCH":return "OK",[b"8"]
            if cmd=="FETCH" and args[-1]=="(RFC822.SIZE)":return "OK",[b"1 (UID 8 RFC822.SIZE 22)"]
            if cmd=="FETCH" and "HEADER.FIELDS" in args[-1]:return "OK",[(b"1 (UID 8 FLAGS () BODY[HEADER]",b"From: person@example.test\r\nSubject: Archive\r\n\r\n"),b")"]
            if cmd=="FETCH":return "OK",[(b"1 (UID 8 BODY[])",b"Subject: X\r\n\r\nhello"),b")"]
            raise AssertionError(args)
    @contextmanager
    def conn(self):yield Fake()
    monkeypatch.setattr(IMAPProvider,"connection",conn)
    p=IMAPProvider("demo@bk.ru","dummy")
    rows,w=p.list("account","INBOX","archive")
    assert rows[0]["uid"]=="8" and rows[0]["epoch"]=="44" and not w
    assert p.raw("INBOX","44","8").endswith(b"hello")
    with pytest.raises(MailError):p.raw("INBOX","43","8")

def test_mcp_no_send_tool():
    from pixelmail import mcp_server
    import asyncio
    names=[x.name for x in asyncio.run(mcp_server.mcp.list_tools())]
    assert set(names)=={"list_accounts","list_folders","search_mail","read_mail"}
