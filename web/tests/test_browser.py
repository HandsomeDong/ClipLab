"""NAS browser tests never contact a platform or read a real profile."""
import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from cliplab_backend.web.browser_client import PlatformBrowser, WindowAction
from cliplab_backend.web import portal as browser
from cliplab_backend.web.portal import OFFICIAL, Portal, allowed_url, work_page
from cliplab_backend.web_main import create_app


OWNER, OTHER = "a" * 48, "b" * 48
SOURCE = "https://www.xiaohongshu.com/explore/demo"
ENDPOINT = "/api/settings/login/xiaohongshu"


async def fake_browser(win):
    win.context = SimpleNamespace(close=AsyncMock())
    win.page = SimpleNamespace(
        url=OFFICIAL[win.platform], is_closed=lambda: False,
        locator=lambda selector: SimpleNamespace(is_visible=AsyncMock(return_value=True)),
        get_by_text=lambda *a, **kw: SimpleNamespace(first=SimpleNamespace(is_visible=AsyncMock(return_value=False))),
        screenshot=AsyncMock(return_value=b"mock screen"),
    )


def test_window_separation_and_timeout(tmp_path):
    async def run():
        portal = Portal(tmp_path)
        portal.open_page = fake_browser
        portal.prepare()
        saved = tmp_path / "xiaohongshu"
        saved.mkdir()
        (saved / "old").write_text("marker")

        async def call(action, owner=OWNER, platform="xiaohongshu"):
            return await portal.command(platform, WindowAction(action=action, window=owner))

        await call("open")
        win = portal.current
        assert win.directory != saved and not (win.directory / "old").exists()
        for action, owner, site, status in [
            ("open", OTHER, "douyin", 409), ("view", OTHER, "xiaohongshu", 410),
            ("cancel", OTHER, "xiaohongshu", 410), ("save", OWNER, "douyin", 410),
            ("save", OWNER, "xiaohongshu", 409), ("remove", OWNER, "xiaohongshu", 409)
        ]:
            with pytest.raises(HTTPException) as error:
                await call(action, owner, site)
            assert error.value.status_code == status
        await call("view")
        with pytest.raises(HTTPException):
            await call("save")  # still on the login page
        await call("cancel")
        assert not win.directory.exists() and (saved / "old").exists()
        await call("open")
        portal.current.last -= 100
        with pytest.raises(HTTPException) as expired:
            await call("view")
        assert expired.value.status_code == 410 and (saved / "old").exists()
        await call("open", OTHER)
        portal.current.page.url = SOURCE
        (portal.current.directory / "new").write_text("marker")
        await call("view", OTHER)
        with pytest.raises(HTTPException):
            await call("save", OTHER)  # redirecting to a note is not proof of a valid account
        portal.current.context.cookies = AsyncMock(return_value=[{"name": "web_session", "value": "fixture"}])
        portal.current.page.evaluate = AsyncMock(return_value={"signed": True})
        await call("save", OTHER)
        assert (saved / "new").exists() and not (saved / "old").exists()
        assert portal.current is None and not list(tmp_path.glob(".pending-*"))
        await call("remove")
        assert not saved.exists()
    asyncio.run(run())


def test_browser_recovery(tmp_path):
    (tmp_path / ".old-douyin").mkdir()
    (tmp_path / ".pending-abandoned").mkdir()
    Portal(tmp_path).prepare()
    assert (tmp_path / "douyin").is_dir()
    assert not (tmp_path / ".pending-abandoned").exists()


@pytest.mark.parametrize("transition", ["closed", "blank", "error", "redirect", "login", "during_capture"])
def test_bilibili_login_does_not_depend_on_the_last_tab(tmp_path, monkeypatch, transition):
    async def run():
        portal = Portal(tmp_path)
        portal.open_page = fake_browser
        portal.prepare()
        saved = tmp_path / "bilibili"
        saved.mkdir()
        (saved / "old").touch()
        check = AsyncMock(return_value=False)
        monkeypatch.setattr(browser, "bilibili_logged_in", check)

        async def send(action, owner=OWNER):
            return await portal.command("bilibili", WindowAction(action=action, window=owner))

        assert (await send("open"))["frame"]
        win = portal.current
        (win.directory / "new").touch()
        if transition == "closed":
            win.page.is_closed = lambda: True
        elif transition == "during_capture":
            async def navigating(**kwargs):
                win.page.url = "about:blank"
                raise RuntimeError("target page closed")
            win.page.screenshot = AsyncMock(side_effect=navigating)
        elif transition != "login":
            win.page.url = {"blank": "about:blank", "error": "chrome-error://chromewebdata/",
                            "redirect": "https://www.bilibili.com/"}[transition]
        result = await send("view")
        if transition != "login":
            assert result["state"] == "checking" and "frame" not in result
        with pytest.raises(HTTPException) as rejected:
            await send("save")
        assert rejected.value.status_code == 409
        assert portal.current is win and (saved / "old").exists()
        check.return_value = None
        with pytest.raises(HTTPException):
            await send("check")
        assert portal.current is win and not win.verified
        check.return_value = True
        with pytest.raises(HTTPException) as other:
            await send("check", OTHER)
        assert other.value.status_code == 410
        state = await send("check")
        assert state["state"] == "verified" and "frame" not in state
        assert (saved / "old").exists() and not (saved / "new").exists()
        assert (await send("save"))["ok"]
        assert (saved / "new").exists() and not (saved / "old").exists()
        win.context.close.assert_awaited_once()
    asyncio.run(run())


@pytest.mark.parametrize("payload, expected", [
    ({"code": 0, "data": {"isLogin": True, "name": "never-return"}}, True),
    ({"code": -101, "data": {"isLogin": False}}, False),
    ({"code": 0, "data": {"isLogin": "true"}}, None),
    ({"code": -1, "data": {"isLogin": True}}, None),
])
def test_bilibili_status_is_boolean_only(monkeypatch, payload, expected):
    monkeypatch.setattr(browser, "public_host", lambda host: host == "api.bilibili.com")
    response = SimpleNamespace(status=200, json=AsyncMock(return_value=payload), dispose=AsyncMock())
    context = SimpleNamespace(request=SimpleNamespace(get=AsyncMock(return_value=response)))
    assert asyncio.run(browser.bilibili_logged_in(context)) is expected
    context.request.get.assert_awaited_once()
    assert context.request.get.await_args.args == (browser.BILI_STATUS,)
    assert context.request.get.await_args.kwargs["max_redirects"] == 0
    response.dispose.assert_awaited_once()


def test_drag_maps_to_viewport_and_releases_on_interruption(tmp_path):
    async def run():
        portal = Portal(tmp_path)
        portal.open_page = fake_browser
        portal.prepare()

        async def send(action, x=None, y=None, owner=OWNER):
            return await portal.command("douyin", WindowAction(action=action, window=owner, x=x, y=y))

        await send("open")
        win = portal.current
        mouse = win.page.mouse = Mock()
        mouse.move, mouse.down, mouse.up = AsyncMock(), AsyncMock(), AsyncMock()
        with pytest.raises(HTTPException):
            await send("move", 0.2, 0.3)
        await send("down", 0.25, 0.5)
        with pytest.raises(HTTPException):
            await send("up", 0.5, 0.5, OTHER)
        await send("move", 0.5, 0.5)
        await send("up", 0.75, 0.5)
        assert mouse.mock_calls == [call.move(304, 380), call.down(), call.move(608, 380),
                                    call.move(912, 380), call.up()]
        assert not win.pressed
        await send("down", 0.25, 0.5)
        await send("release")
        assert not win.pressed and mouse.up.await_count == 2
        win.page.url = "https://outside.invalid/"
        with pytest.raises(HTTPException):
            await send("down", 0.25, 0.5)
        assert mouse.down.await_count == 2 and portal.current is None
    asyncio.run(run())


@pytest.mark.parametrize("platform", OFFICIAL)
def test_official_domains_only(platform):
    assert allowed_url(platform, OFFICIAL[platform], top=True)
    for url in ("file:///etc/passwd", "http://127.0.0.1", "https://user@www.douyin.com/",
                "https://www.douyin.com.attacker.test/", "https://localhost", "https://www.douyin.com:444/"):
        assert not allowed_url(platform, url, top=False)
    assert not work_page(platform, httpx.URL(OFFICIAL[platform]))
    with pytest.raises(ValidationError):
        WindowAction(action="open", url="https://example.org", window=OWNER)
    with pytest.raises(ValidationError):
        WindowAction(action="click", window=OWNER, x=-1)


def test_login_context_only_used_for_work_pages():
    assert work_page("xiaohongshu", httpx.URL(SOURCE))
    assert work_page("bilibili", httpx.URL("https://api.bilibili.com/x/player/playurl"))
    assert work_page("douyin", httpx.URL("https://www.douyin.com/share/video/123/"))
    assert not work_page("douyin", httpx.URL("https://www.douyin.com/logout"))
    assert not work_page("bilibili", httpx.URL("https://api.bilibili.com/x/user"))
    assert not work_page("douyin", httpx.URL(SOURCE))
    assert not work_page("xiaohongshu", httpx.URL("https://xhslink.com/explore/demo"))


def test_douyin_resources_are_not_login_origins():
    for host in browser.DOUYIN_STATIC:
        assert allowed_url("douyin", "https://" + host + "/", top=False)
        assert not allowed_url("douyin", "https://" + host + "/", top=True)
        assert not allowed_url("xiaohongshu", "https://" + host + "/", top=False)
        assert not allowed_url("douyin", "http://" + host + "/", top=False)
        assert not allowed_url("douyin", "https://" + host + ".example.org/", top=False)


def test_douyin_verification_popup_and_owner_bound_numeric_input(tmp_path):
    async def run():
        portal = Portal(tmp_path)
        portal.open_page = fake_browser
        portal.prepare()

        async def send(action, key="", owner=OWNER):
            return await portal.command("douyin", WindowAction(action=action, window=owner, key=key))

        await send("open")
        win = portal.current
        root = win.page
        root.bring_to_front = AsyncMock()
        root.on = Mock()
        portal.bind_page(win, root)
        popup = root.on.call_args.args[1]
        external = SimpleNamespace(url="https://outside.invalid/", is_closed=lambda: False, close=AsyncMock())
        await popup(external)
        external.close.assert_awaited_once()
        assert win.page is root and not win.parents

        field = SimpleNamespace(evaluate=AsyncMock(return_value=True), press=AsyncMock())
        frame = SimpleNamespace(url="https://www.douyin.com/", query_selector=AsyncMock(return_value=field))
        child = SimpleNamespace(url="https://www.douyin.com/verify", is_closed=lambda: False,
                                close=AsyncMock(), bring_to_front=AsyncMock(), on=Mock(),
                                frames=[frame], screenshot=AsyncMock(return_value=b"mock frame"))
        await popup(child)
        assert win.page is child and (await send("view"))["popup"] is True
        with pytest.raises(HTTPException):
            await send("save")
        with pytest.raises(HTTPException):
            await send("key", "7", OTHER)
        field.press.assert_not_awaited()
        assert await send("key", "7") == {"ok": True}
        field.press.assert_awaited_once_with("7", timeout=1200)
        frame.url = "https://outside.invalid/"
        with pytest.raises(HTTPException):
            await send("key", "8")
        assert field.press.await_count == 1
        assert not (await send("back"))["popup"]
        assert win.page is root
        child.close.assert_awaited_once()
        await popup(child)
        child.is_closed = lambda: True
        assert not (await send("view"))["popup"] and win.page is root
        win.context.close.assert_not_awaited()
        await send("cancel")

    asyncio.run(run())
    for invalid in ["Enter", "a", "F12", "12", "Control+V", " "]:
        with pytest.raises(ValidationError):
            WindowAction(action="key", window=OWNER, key=invalid)


def test_xiaohongshu_limit_never_replaces_saved_profile(tmp_path):
    async def run():
        portal = Portal(tmp_path)
        portal.open_page = fake_browser
        portal.prepare()
        saved = tmp_path / "xiaohongshu"
        saved.mkdir()
        (saved / "old").touch()
        async def send(action):
            return await portal.command("xiaohongshu", WindowAction(action=action, window=OWNER))
        await send("open")
        page = portal.current.page
        page.url = "https://www.xiaohongshu.com/notice"
        page.get_by_text = lambda *a, **kw: SimpleNamespace(first=SimpleNamespace(is_visible=AsyncMock(return_value=True)))
        assert (await send("view"))["restricted"] is True
        with pytest.raises(HTTPException) as e:
            await send("save")
        assert e.value.status_code == 409
        await send("cancel")
        assert (saved / "old").exists()
    asyncio.run(run())


def test_one_shared_account_across_devices_and_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPLAB_BROWSER", "1")
    monkeypatch.setenv("CLIPLAB_AUTH", "none")
    monkeypatch.delenv("CLIPLAB_ORIGIN", raising=False)
    monkeypatch.delenv("CLIPLAB_REQUIRE_MOUNTS", raising=False)
    uses = []
    async def ipc(self, path, body, timeout=40):
        if path == "/window/xiaohongshu":
            return httpx.Response(200, json={"ok": True, "private": "internal-only"})
        assert path == "/resolve/xiaohongshu"
        uses.append(body)
        return httpx.Response(200, json=dict(platform="xiaohongshu", shareUrl=SOURCE,
            resolvedId="fixture", title="test", author="mock", duration=0, mediaType="gallery",
            imageUrls=["https://p.xhscdn.com/fixture.jpg"]))

    def media(request):
        assert request.url.host == "p.xhscdn.com" and "cookie" not in request.headers
        return httpx.Response(200, content=b"\xff\xd8\xfftest-image")

    def app():
        return create_app(data=tmp_path / "data", keys=tmp_path / "keys",
                          downloads=tmp_path / "media", start_worker=True)
    monkeypatch.setattr(PlatformBrowser, "_post", ipc)
    monkeypatch.setattr("cliplab_backend.web.queue.PublicTransport", lambda check: httpx.MockTransport(media))
    headers = {"X-ClipLab": "web"}
    with TestClient(app(), headers=headers) as computer:
        assert computer.post("/api/settings", json={"layout": "flat", "reserveGB": 0}).is_success
        assert computer.post("/api/settings/cookies/xiaohongshu", json={"value": "fixture=manual"}).is_success
        save = {"action": "save", "window": OWNER}
        assert computer.post(ENDPOINT, json=save, headers={"Origin": "https://external.invalid"}).status_code == 403
        assert computer.post(ENDPOINT, json={**save, "url": SOURCE}).status_code == 422
        assert computer.post(ENDPOINT, json=save).json() == {"ok": True}
        assert computer.post("/resolve/xiaohongshu", json={}).status_code in (404, 405)
        assert not computer.cookies
    with TestClient(app(), headers=headers) as phone:
        settings = phone.get("/api/settings")
        assert "fixture=manual" not in settings.text and OWNER not in settings.text
        assert settings.json()["profiles"]["xiaohongshu"] and not settings.json()["profiles"]["douyin"]
        assert phone.post("/api/tasks/download", json={"shareUrl": SOURCE}).is_success
        for _ in range(100):
            job = phone.get("/api/tasks").json()["tasks"][0]
            if job["status"] in ("failed", "succeeded"):
                break
            time.sleep(0.05)
        assert job["status"] == "succeeded", job
        assert uses == [{"source": SOURCE}]
        assert phone.post(ENDPOINT, json={"action": "remove"}).is_success
        assert not phone.cookies
    with TestClient(app(), headers=headers) as tablet:
        status = tablet.get("/api/settings").json()
        assert not status["profiles"]["xiaohongshu"] and status["cookies"]["xiaohongshu"]
