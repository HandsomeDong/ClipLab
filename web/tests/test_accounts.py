"""All responses and credentials are synthetic. No live domains are contacted."""
import asyncio
import base64
import secrets
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from fastapi.testclient import TestClient

from cliplab_backend.web import accounts, bili_qr
from cliplab_backend.web.pairing import ImportEnvelope, PairAction, Pairing
from cliplab_backend.web.store import Store
from cliplab_backend.web_main import create_app

OWNER = "1" * 48
BILI = "/api/settings/bili-qr"
PAIR = "/api/settings/pair/xiaohongshu"
IMPORT = "/api/pair/import"
SETTINGS = "/api/settings"
SECRET = "web_session=fixture-only-test"


@pytest.fixture
def ui(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPLAB_AUTH", "none")
    for k in ["CLIPLAB_BROWSER", "CLIPLAB_ORIGIN", "CLIPLAB_REQUIRE_MOUNTS"]:
        monkeypatch.delenv(k, raising=False)
    def offline(request):
        raise AssertionError("unexpected login network call")
    monkeypatch.setattr(accounts.network, "PublicTransport", lambda check: httpx.MockTransport(offline))
    app = create_app(data=tmp_path/"data", keys=tmp_path/"keys", downloads=tmp_path/"downloads", start_worker=False)
    with TestClient(app, headers={"X-ClipLab": "web"}) as client:
        class OnServerLoop:
            def __getattr__(self, name):
                return lambda *args: client.portal.call(getattr(app.state.store, name), *args)
        yield client, OnServerLoop()


def test_pasted_cookies_are_verified_individually_and_never_echoed(ui, monkeypatch):
    client, store = ui
    store.save_account("douyin", "desktop", "sessionid=previous")
    store.save_account("tiktok", "browser")
    checked = []

    def verify(platform, value):
        checked.append((platform, value))
        return "restricted" if platform == "douyin" else "verified"

    monkeypatch.setattr(accounts, "check_cookie", verify)
    for platform, value, status in [("douyin", "sessionid=denied", 409),
                                    ("bilibili", "SESSDATA=valid%2B; extra=ab==", 200)]:
        response = client.post(f"{SETTINGS}/cookies/{platform}", json={"value": value, "verify": True})
        assert response.status_code == status and value not in response.text
    bundle = '{"format":"ClipLab-Cookies/1","cookies":[["douyin","sessionid=denied"]]}'
    invalid = client.post(SETTINGS + "/cookies/kuaishou", json={"value": bundle, "verify": True})
    assert invalid.status_code == 400 and "denied" not in invalid.text
    assert checked == [("douyin", "sessionid=denied"), ("bilibili", "SESSDATA=valid%2B; extra=ab==")]
    assert store.cookie("douyin") == "sessionid=previous" and store.account("douyin") == "desktop"
    assert store.cookie("bilibili") == "SESSDATA=valid%2B; extra=ab=="
    assert store.account("tiktok") == "browser" and store.cookie("kuaishou") == ""
    response = client.get(SETTINGS)
    assert response.json()["accounts"]["bilibili"] == "manual"
    assert not any(token in response.text for token in ("previous", "denied", "valid%2B"))


def test_direct_bili_qr_owner_and_confirm_before_save(ui, monkeypatch):
    client, store = ui
    store.save_account("bilibili", "manual", "old=fixture")
    responses = iter([86101, 86090, 0])
    url = "https://account.bilibili.com/h5-app/passport/login/scan?key=fixture-only"

    def send(request):
        if request.url.path.endswith("/generate"):
            return httpx.Response(200, json={"code": 0, "data": {"url": url, "qrcode_key": "test-ticket"}})
        if request.url.path.endswith("/poll"):
            code = next(responses)
            headers = {"set-cookie": "SESSDATA=sensitive-test-only; Domain=.bilibili.com; Path=/; Secure"} if not code else {}
            return httpx.Response(200, headers=headers, json={"code": 0, "data": {"code": code, "refresh_token": "internal"}})
        assert str(request.url) == accounts.STATUS_URL["bilibili"]
        assert request.headers["cookie"] == "SESSDATA=sensitive-test-only"
        return httpx.Response(200, json={"code": 0, "data": {"isLogin": True, "name": "private-test-only"}})

    monkeypatch.setattr(accounts.network, "PublicTransport", lambda check: httpx.MockTransport(send))
    def command(action, key=OWNER):
        res = client.post(BILI, json={"action": action, "window": key})
        assert all(x not in res.text for x in ["test-ticket", "sensitive-test-only", "private-test-only", "internal", url])
        return res

    clock = time.monotonic()
    monkeypatch.setattr(bili_qr, "time", type("Time", (), {"monotonic": lambda: clock}))
    result = command("open").json()
    assert result["state"] == "waiting" and base64.b64decode(result["qr"]).startswith(b"\x89PNG")
    assert command("save").status_code == 409
    assert command("view", "2"*48).status_code == 410
    assert command("cancel", "2"*48).status_code == 410
    for expected in ("waiting", "scanned", "verified"):
        clock += 3
        assert command("view").json()["state"] == expected
    assert store.cookie("bilibili") == "old=fixture"
    assert command("save").is_success and command("save").status_code == 410
    assert store.cookie("bilibili") == "SESSDATA=sensitive-test-only"
    assert client.get(SETTINGS).json()["accounts"]["bilibili"] == "qr"
    assert "sensitive-test-only" not in client.get(SETTINGS).text
    assert command("open").is_success
    clock += 181
    assert command("view").json()["state"] == "expired"


@pytest.mark.parametrize("url", ["https://bilibili.com.example.org/", "http://account.bilibili.com/",
                                 "https://example.org@passport.bilibili.com/"])
def test_reject_external_qr(ui, monkeypatch, url):
    client, _ = ui
    def offline(req):
        return httpx.Response(200, json={"code": 0, "data": {"url": url, "qrcode_key": "fixture-only"}})
    monkeypatch.setattr(accounts.network, "PublicTransport", lambda check: httpx.MockTransport(offline))
    res = client.post(BILI, json={"window": OWNER, "action": "open"})
    assert res.status_code == 502 and url not in res.text


def envelope(code, value=SECRET):
    _, platform, ticket, encoded = code.split(".")
    key = base64.urlsafe_b64decode(encoded + "=")
    nonce = secrets.token_bytes(12)
    aad = f"ClipLab/pair/v1/{platform}/{ticket}".encode()
    data = nonce + AESGCM(key).encrypt(nonce, value.encode(), aad)
    return {"ticket": ticket, "payload": base64.b64encode(data).decode()}, key, aad


def test_pair_file_one_use_authenticated_acceptance_and_source(ui, monkeypatch, tmp_path):
    client, store = ui
    store.save_account("xiaohongshu", "browser")
    cmd = {"action": "start", "window": OWNER}
    created = client.post(PAIR, json=cmd).json()
    assert "code" not in created
    file = tmp_path/"data"/created["file"]
    body, key, aad = envelope(file.read_text())
    assert SECRET not in str(body)
    assert "CL1." not in client.post(PAIR, json={**cmd, "action": "view"}).text
    assert client.post(PAIR, json={**cmd, "window": "b"*48}).status_code == 409
    tampered = {**body, "payload": base64.b64encode(b"x"*56).decode()}
    assert client.post(IMPORT, json=tampered).status_code == 400
    assert store.account("xiaohongshu") == "browser"

    def send(request):
        assert request.headers["cookie"] == SECRET
        assert str(request.url) == accounts.STATUS_URL["xiaohongshu"]
        return httpx.Response(200, text='<script>window.__INITIAL_STATE__={"user":{"loggedIn":true}}</script>')
    monkeypatch.setattr(accounts.network, "PublicTransport", lambda check: httpx.MockTransport(send))
    result = client.post(IMPORT, json=body)
    assert result.is_success and SECRET not in result.text and not file.exists()
    receipt = base64.b64decode(result.json()["receipt"])
    assert AESGCM(key).decrypt(receipt[:12], receipt[12:], aad+b"/result") == b"saved"
    assert client.post(IMPORT, json=body).status_code == 410
    assert store.account("xiaohongshu") == "desktop" and store.cookie("xiaohongshu") == SECRET
    assert SECRET not in client.get(SETTINGS).text
    assert client.post("/api/settings/use/xiaohongshu/browser", json={}).status_code == 409
    assert client.post(SETTINGS+"/cookies/xiaohongshu", json={"value":"visitor=1"}).status_code == 409
    assert store.cookie("xiaohongshu") == SECRET
    assert client.post(SETTINGS+"/cookies/xiaohongshu", json={"value":SECRET, "verify":True}).is_success
    assert store.account("xiaohongshu") == "manual" and store.get("browser_xiaohongshu")


@pytest.mark.parametrize("result", ["guest", "restricted", "unknown"])
def test_failed_pair_preserves_account(ui, monkeypatch, tmp_path, result):
    client, store = ui
    store.save_account("xiaohongshu", "manual", "old=fixture")
    cmd = {"action": "start", "window": OWNER}
    created = client.post(PAIR, json=cmd).json()
    file = tmp_path/"data"/created["file"]
    body, _, _ = envelope(file.read_text())
    monkeypatch.setattr(accounts, "check_cookie", lambda p, v: result)
    assert client.post(IMPORT, json=body).status_code == 409 and not file.exists()
    assert client.post(PAIR, json={**cmd, "action": "view"}).json()["state"] == "failed"
    assert store.cookie("xiaohongshu") == "old=fixture"


def test_expiration_cancel_and_concurrent_replay(tmp_path):
    async def check():
        store = Store(tmp_path/"data", tmp_path/"keys", password_required=False)
        pairing = Pairing(tmp_path/"data")
        cmd = PairAction(action="start", window=OWNER)
        f = pairing.command("douyin", cmd, False)
        pairing.deadline = 0
        pairing.expire()
        assert not (tmp_path/"data"/f["file"]).exists()
        code = pairing.command("xiaohongshu", cmd, True)["code"]
        body = ImportEnvelope(**envelope(code)[0])
        event = asyncio.Event()
        async def delay(*args):
            await event.wait()
        task = asyncio.create_task(pairing.receive(body, store, delay))
        await asyncio.sleep(0)
        with pytest.raises(HTTPException) as err:
            await pairing.receive(body, store, delay)
        assert err.value.status_code == 410
        pairing.command("xiaohongshu", PairAction(action="cancel", window=OWNER), True)
        event.set()
        with pytest.raises(HTTPException):
            await task
        assert not store.cookie("xiaohongshu")
        store.close()
    asyncio.run(check())


def test_guest_and_restricted_session_are_not_valid(monkeypatch):
    responses = iter([(200, '{"user":{"userInfo":{"guest":true}}}'), (200, "300012 当前网络存在风险"),
                      (200, '{"user":{}}'), (302, "redirect")])
    def mock(req):
        status, body = next(responses)
        return httpx.Response(status, text="window.__INITIAL_STATE__="+body, headers={"location":"https://example.org"})
    monkeypatch.setattr(accounts.network, "PublicTransport", lambda check: httpx.MockTransport(mock))
    for expected in ("guest", "restricted", "unknown", "unknown"):
        assert accounts.check_cookie("xiaohongshu", SECRET) == expected


def test_dynamic_only_status_check(monkeypatch):
    browser = AsyncMock()
    browser.enabled = True
    browser.verify.return_value = "verified"
    monkeypatch.setattr(accounts, "check_cookie", lambda p, c: "dynamic")
    asyncio.run(accounts.require_account("xiaohongshu", SECRET, browser))
    browser.verify.assert_awaited_once_with("xiaohongshu", SECRET)
    monkeypatch.setattr(accounts, "check_cookie", lambda p, c: "restricted")
    with pytest.raises(HTTPException):
        asyncio.run(accounts.require_account("xiaohongshu", SECRET, browser))
    assert browser.verify.await_count == 1


def test_web_login_header_stays_on_first_party():
    from cliplab_backend.services.media_web import client_for, job_transport

    calls = []
    def record(req):
        calls.append(req.headers.get("cookie"))
        if len(calls) == 1:
            return httpx.Response(302, headers={"location": "https://www.iesdouyin.com/share/video/42/"})
        return httpx.Response(200)
    token = job_transport.set(lambda: httpx.MockTransport(record))
    try:
        with client_for("douyin", "sessionid=fixture", media=True) as client:
            client.get("https://www.douyin.com/share/video/42/")
            client.get("https://test.douyinvod.com/media")
            client.get("https://v.douyin.com/mock/")
    finally:
        job_transport.reset(token)
    assert calls == ["sessionid=fixture", None, None, None]
