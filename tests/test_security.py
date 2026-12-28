"""Offline regression tests for API and message safety. No real mail."""
from tempfile import TemporaryDirectory
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from pixelmail.core import Store, safe_header, normalize_recipients, quote_imap, MailError, TextHTML
from pixelmail.provider import Service
from pixelmail.web import create_app

@pytest.fixture
def client(tmp_path):
    store=Store(tmp_path/"security.sqlite3", demo=True)
    app=create_app(store)
    with TestClient(app,base_url="http://127.0.0.1:8766",raise_server_exceptions=False) as c:
        yield c, {"x-pixelmail-token": app.state.token}, store

def test_missing_token(client):
    c,h,s=client
    assert c.get("/api/status").status_code==403

def test_wrong_token(client):
    c,h,s=client
    assert c.get("/api/status",headers={"x-pixelmail-token":"wrong"}).status_code==403

def test_host(client):
    c,h,s=client
    assert c.get("/",headers={"host":"evil.example.test"}).status_code==403

@pytest.mark.parametrize("extra",[{"origin":"https://evil.example.test"},{"sec-fetch-site":"cross-site"}])
def test_cross_origin(client,extra):
    c,h,s=client
    assert c.get("/api/status",headers={**h,**extra}).status_code==403

def test_valid_auth_csp(client):
    c,h,s=client
    assert c.get("/api/status",headers=h).status_code==200
    assert "script-src 'self'" in c.get("/").headers["Content-Security-Policy"]

def test_declared_size_limit(client):
    c,h,s=client
    assert c.post("/api/send",headers={**h,"content-length":"999999999"},json={}).status_code==413

def test_streaming_size_limit(client,monkeypatch):
    from pixelmail import web
    monkeypatch.setattr(web,"REQUEST_LIMIT",64)
    c,h,s=client
    assert c.post("/api/send",headers=h,content=iter([b"A"*40,b"B"*40])).status_code==413

@pytest.mark.parametrize("call",[lambda:safe_header("X\r\nBcc: other@example.test"),lambda:normalize_recipients("a@example.test\r\nBcc:b@example.test"),lambda:quote_imap("INBOX\r\nDELETE")])
def test_protocol_injection(call):
    with pytest.raises(MailError):call()

def test_html_mail_is_text():
    p=TextHTML()
    p.feed("<p>Visible</p><script>hidden</script><img src='https://example.test/track'>")
    assert "Visible" in "".join(p.chunks)
    assert "hidden" not in "".join(p.chunks)
    assert "https://" not in "".join(p.chunks)

def test_confirm_exact_and_no_duplicate(client):
    c,h,s=client
    d=Service(s).draft("demo","recipient@example.test","Test","Offline")
    assert c.post("/api/send",headers=h,json={"draft":d["id"],"confirmation":"wrong"}).status_code==400
    assert c.post("/api/send",headers=h,json={"draft":d["id"],"confirmation":d["confirmation"]}).json()["status"]=="demo_sent"
    assert c.post("/api/send",headers=h,json={"draft":d["id"],"confirmation":d["confirmation"]}).status_code==400

@pytest.mark.parametrize("payload",["{bad JSON","{}","[]","null"])
def test_malformed_request(client,payload):
    c,h,s=client
    for route in ("send","account"):
        assert c.post("/api/"+route,headers=h,content=payload).status_code==400
