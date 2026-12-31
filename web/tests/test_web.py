"""Web-only tests. Use a temporary SQLite file and synthetic in-memory platform responses."""
import asyncio
import json
import socket
import time
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient

from cliplab_backend.services.media_web import MediaError, client_for, job_transport
from cliplab_backend.web.network import PublicTransport
from cliplab_backend.web.queue import Downloads, checked_folder
from cliplab_backend.web.store import Store
from cliplab_backend.web_main import check_directories, create_app


URL = "https://www.xiaohongshu.com/explore/demo?xsec_token=private-test-value"
LINK = URL.split("?")[0]
PASSWORD = "test-only-password"


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
    monkeypatch.delenv("CLIPLAB_AUTH", raising=False)
    monkeypatch.delenv("CLIPLAB_ORIGIN", raising=False)
    monkeypatch.delenv("CLIPLAB_REQUIRE_MOUNTS", raising=False)


def server(tmp, workers=False):
    return create_app(data=tmp / "data", keys=tmp / "keys", downloads=tmp / "素材 文件夹", start_worker=workers)


def login(client, root):
    code = root / "data/setup-code.txt"
    body = {"password": PASSWORD}
    if code.exists():
        body["setupCode"] = code.read_text()
    assert client.post("/api/login", json=body).status_code == 200
    assert not code.exists()


@pytest.fixture
def session(tmp_path):
    with TestClient(server(tmp_path), headers={"X-ClipLab": "web"}) as client:
        login(client, tmp_path)
        yield client


def test_authorization_and_origins(tmp_path):
    with TestClient(server(tmp_path)) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/session").json() == {"setup": True, "authenticated": False}
        assert client.get("/api/tasks").status_code == 401
        assert client.get("/api/logs").status_code == 404
        assert client.get("/api/models").status_code == 404
        assert client.get("/docs").status_code == 404
        assert client.post("/api/login", json={"password": PASSWORD}).status_code == 403
        client.headers["X-ClipLab"] = "web"
        result = client.post("/api/login", json={"password": PASSWORD, "setupCode": "invalid"})
        assert result.status_code == 401 and PASSWORD not in result.text
        login(client, tmp_path)
        assert client.post("/api/history/clear", json={}, headers={"origin": "https://untrusted.invalid"}).status_code == 403
        for key in ["cookie", "outputDirectory", "inputPath", "douyinCookie"]:
            result = client.post("/api/tasks/download", json={"shareUrl": URL, key: "secret"})
            assert result.status_code == 422
            assert "secret" not in result.text and "private-test-value" not in result.text
        assert client.post("/api/password", json={"password": PASSWORD, "newPassword": "changed-only"}).is_success
        assert client.get("/api/tasks").status_code == 401
        assert client.post("/api/login", json={"password": PASSWORD}).status_code == 401
        assert client.post("/api/login", json={"password": "changed-only"}).is_success


def test_home_mode_without_login(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPLAB_AUTH", "none")
    headers = {"X-ClipLab": "web"}
    with TestClient(server(tmp_path), headers=headers) as client:
        assert not (tmp_path / "data/setup-code.txt").exists()
        assert client.get("/api/session").json() == {
            "authenticated": True, "setup": False, "passwordless": True
        }
        for url in ("login", "logout", "password", "token/create", "token/revoke"):
            # A built frontend mounts StaticFiles at /, which rejects unknown POSTs with 405.
            assert client.post("/api/" + url, json={}).status_code in (404, 405)
        assert client.get("/api/settings").is_success
        assert client.post("/api/tasks/download", json={"shareUrl": URL},
                           headers={"origin": "https://untrusted.invalid"}).status_code == 403
        assert not client.get("/api/tasks").json()["tasks"]
        job = client.post("/api/tasks/download", json={"shareUrl": URL}).json()["tasks"][0]
        assert job["status"] == "queued" and not client.cookies
    with TestClient(server(tmp_path), headers=headers) as phone:
        assert phone.get("/api/tasks").json()["tasks"][0]["id"] == job["id"]
        assert phone.post(f"/api/tasks/{job['id']}/cancel", json={}).is_success
        assert not (tmp_path / "data/setup-code.txt").exists()


def test_home_upgrade_and_restore(tmp_path, monkeypatch):
    setup = tmp_path / "data/setup-code.txt"
    headers = {"X-ClipLab": "web"}
    with TestClient(server(tmp_path)):
        assert setup.is_file()
    monkeypatch.setenv("CLIPLAB_AUTH", "none")
    with TestClient(server(tmp_path)) as client:
        assert not setup.exists()
        assert client.get("/api/tasks").is_success
    monkeypatch.setenv("CLIPLAB_AUTH", "password")
    with TestClient(server(tmp_path), headers=headers) as client:
        assert setup.is_file()
        login(client, tmp_path)
    monkeypatch.setenv("CLIPLAB_AUTH", "none")
    with TestClient(server(tmp_path)) as client:
        assert client.get("/api/settings").is_success
    monkeypatch.delenv("CLIPLAB_AUTH")
    with TestClient(server(tmp_path), headers=headers) as client:
        assert not setup.exists()
        assert client.get("/api/tasks").status_code == 401
        login(client, tmp_path)


def test_auth_mode_typo_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPLAB_AUTH", "offf")
    with pytest.raises(ValueError, match="CLIPLAB_AUTH"):
        server(tmp_path)


def test_submit_only_token_and_android_draft(session):
    token = session.post("/api/token/create", json={}).json()["token"]
    auth = {"Authorization": "Bearer " + token}
    with httpx.Client(transport=session._transport, base_url="http://testserver", headers=auth) as phone:
        assert phone.get("/api/settings").status_code == 401
        assert phone.get("/api/tasks").status_code == 401
        assert phone.post("/api/history/clear", json={}).status_code == 401
        draft = phone.post("/share-target", data={"text": "分享 " + URL})
        assert draft.status_code == 303 and URL in unquote(draft.headers["location"])
        assert not session.get("/api/tasks").json()["tasks"]
        assert phone.post("/api/tasks/download", json={"shareUrl": URL}).json()["tasks"][0]["status"] == "queued"
        assert session.post("/api/token/revoke", json={}).is_success
        assert phone.post("/api/tasks/download", json={"shareUrl": URL}).status_code == 401


def test_encrypted_history_and_relative_folders(session, tmp_path):
    assert session.post("/api/settings/cookies/xiaohongshu", json={"value": "test=private-cookie"}).is_success
    assert session.post("/api/settings", json={"layout": "month"}).is_success
    result = session.post("/api/tasks/download", json={"shareUrls": ["复制 " + URL, URL, "http://127.0.0.1/a"]}).json()
    assert len({task["id"] for task in result["tasks"]}) == 2
    assert "已提交 2 条" in result["message"] and "跳过" not in result["message"]
    assert result["failed"][0]["index"] == 2
    feed = session.get("/api/tasks").json()
    job = feed["tasks"][0]
    assert len(feed["tasks"]) == 2 and job["folder"].startswith("小红书/")
    assert job["link"] == LINK and "private-test-value" not in str(feed)
    assert "private-cookie" not in session.get("/api/settings").text
    raw = b"".join(p.read_bytes() for p in (tmp_path / "data").glob("web.sqlite3*"))
    for secret in (b"private-test-value", b"private-cookie", PASSWORD.encode()):
        assert secret not in raw
    assert session.post("/api/history/clear", json={}).is_success
    assert session.get("/api/tasks").json()["tasks"]
    assert session.post(f"/api/tasks/{job['id']}/cancel", json={}).is_success
    assert session.post(f"/api/tasks/{job['id']}/retry", json={}).is_success


def test_queue_recovers_persists_and_does_not_replace_existing_content(tmp_path, monkeypatch):
    path = tmp_path / "素材 文件夹"
    calls = []

    def intercept(request):
        calls.append((str(request.url), request.headers.get("cookie")))
        if request.url.host == "www.xiaohongshu.com":
            return httpx.Response(200, text="""<script>window.__INITIAL_STATE__={"note":{"note":{
             "noteId":"demo","title":"海景作品","imageList":[{"urlDefault":"https://p.xhscdn.com/1"}]}}}</script>""")
        assert request.url.host == "p.xhscdn.com"
        return httpx.Response(200, content=b"\xff\xd8\xfftest-image")

    monkeypatch.setattr("cliplab_backend.web.queue.PublicTransport", lambda check: httpx.MockTransport(intercept))
    with TestClient(server(tmp_path), headers={"X-ClipLab": "web"}) as client:
        login(client, tmp_path)
        client.post("/api/settings", json={"layout": "flat", "reserveGB": 0})
        client.post("/api/settings/cookies/xiaohongshu", json={"value": "fixture=ok"})
        job_id = client.post("/api/tasks/download", json={"shareUrl": URL}).json()["tasks"][0]["id"]
    store = Store(tmp_path / "data", tmp_path / "keys")
    store.update(job_id, status="running", progress=64)
    store.close()
    original = path / "海景作品"
    original.mkdir()
    (original / "001.jpg").write_bytes(b"original")
    with TestClient(server(tmp_path, True), headers={"X-ClipLab": "web"}) as client:
        login(client, tmp_path)
        for _ in range(80):
            job = client.get("/api/tasks").json()["tasks"][0]
            if job["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.05)
        assert job["status"] == "succeeded", job
        assert job["path"] == "海景作品 (2)"
        assert (path / job["path"] / "001.jpg").read_bytes() == b"\xff\xd8\xfftest-image"
        assert calls == [(URL, "fixture=ok"), ("https://p.xhscdn.com/1", None)]
        assert client.post("/api/history/clear", json={}).is_success
        assert (original / "001.jpg").read_bytes() == b"original"
        assert (path / job["path"] / "001.jpg").exists()
    assert not list(path.glob(".cliplab-*"))


def test_same_link_and_same_work_are_independent_downloads(tmp_path, monkeypatch):
    media_dir = tmp_path / "素材 文件夹"
    video = b"\0\0\0\x18ftypmp42" + bytes(64)

    def intercept(request):
        if request.url.host == "www.iesdouyin.com":
            item = {"aweme_id": "42", "desc": "重下",
                    "video": {"play_addr": {"url_list": ["https://v.douyinvod.com/post"]}}}
            value = {"loaderData": {"video": {"videoInfoRes": {"item_list": [item]}}}}
            return httpx.Response(200, text="<script>window._ROUTER_DATA=" + json.dumps(value) + "</script>")
        assert request.url.host == "v.douyinvod.com"
        return httpx.Response(200, content=video)

    monkeypatch.setattr("cliplab_backend.web.queue.PublicTransport", lambda check: httpx.MockTransport(intercept))
    with TestClient(server(tmp_path, True), headers={"X-ClipLab": "web"}) as client:
        login(client, tmp_path)
        client.post("/api/settings", json={"layout": "flat", "reserveGB": 0, "concurrency": 3})
        url = "https://www.douyin.com/video/42"
        response = client.post("/api/tasks/download", json={
            "shareUrls": [url, url, "https://www.iesdouyin.com/share/video/42/"]}).json()
        assert response["message"] == "已提交 3 条"
        assert len({t["id"] for t in response["tasks"]}) == 3

        def wait_for_all(total):
            for _ in range(100):
                jobs = client.get("/api/tasks").json()["tasks"]
                if len(jobs) == total and all(t["status"] == "succeeded" for t in jobs):
                    return {job["id"]: job["path"] for job in jobs}
                time.sleep(0.05)
            pytest.fail(str(jobs))

        before = wait_for_all(3)
        assert client.post("/api/tasks/download", json={"shareUrl": url}).json()["message"] == "已提交 1 条"
        assert client.post("/api/tasks/" + next(iter(before)) + "/retry", json={}).is_success
        after = wait_for_all(5)
        assert before.items() <= after.items()
        assert set(after.values()) == {"重下.mp4", *(f"重下 ({i}).mp4" for i in range(2, 6))}
        assert all((media_dir / name).read_bytes() == video for name in after.values())


def test_space_reservation_pauses_queue(tmp_path):
    async def run():
        store = Store(tmp_path / "data", tmp_path / "keys")
        store.preferences.reserveGB = 10000
        queue = Downloads(store, tmp_path)
        job_id = queue.enqueue(URL)["id"]
        task = asyncio.create_task(queue.run())
        await asyncio.sleep(0.05)
        assert queue.paused and store.job(job_id)["status"] == "queued"
        queue.stop()
        await task
        store.close()
    asyncio.run(run())


def test_mount_and_directory_guards(tmp_path, monkeypatch):
    outside = tmp_path / "elsewhere"
    media = tmp_path / "existing folder"
    media.mkdir()
    with pytest.raises(MediaError):
        checked_folder(media, "../elsewhere")
    with pytest.raises(RuntimeError, match="嵌套"):
        check_directories((media, media / "data", tmp_path / "keys"), False)
    monkeypatch.setattr(Path, "read_text", lambda path: "")
    with pytest.raises(RuntimeError, match="没有挂载"):
        check_directories((media, tmp_path / "data", tmp_path / "keys"), True)
    assert not outside.exists()
    try:
        (media / "抖音").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        return
    with pytest.raises(MediaError):
        checked_folder(media, "抖音")


def test_bad_key_is_rejected(tmp_path):
    data, keys = tmp_path / "data", tmp_path / "keys"
    Store(data, keys).close()
    with pytest.raises(RuntimeError, match="缺少"):
        Store(data, tmp_path / "other")


def test_two_platforms_same_title_no_overwrite_and_token_free_history(tmp_path, monkeypatch):
    video = b"\0\0\0\x18ftypmp42" + bytes(64)
    media = tmp_path / "素材 文件夹"
    media.mkdir()
    (media / "同名.mp4").write_bytes(b"original")

    def intercept(request):
        if request.url.host == "www.iesdouyin.com":
            item = {"aweme_id": "123", "desc": "同名",
                    "video": {"play_addr": {"url_list": ["https://v.douyinvod.com/video"]}}}
            value = {"loaderData": {"video": {"videoInfoRes": {"item_list": [item]}}}}
            return httpx.Response(200, text="<script>window._ROUTER_DATA=" + json.dumps(value) + "</script>")
        if request.url.host == "www.kuaishou.com":
            post = {"photo": {"caption": "同名", "photoUrl": "https://cdn.kwaicdn.com/video"}}
            return httpx.Response(200, text="<script>window.INIT_STATE=" + json.dumps(post) + "</script>")
        assert request.url.host in ("v.douyinvod.com", "cdn.kwaicdn.com")
        return httpx.Response(200, content=video)

    monkeypatch.setattr("cliplab_backend.web.queue.PublicTransport", lambda check: httpx.MockTransport(intercept))
    with TestClient(server(tmp_path, True), headers={"X-ClipLab": "web"}) as client:
        login(client, tmp_path)
        client.post("/api/settings", json={"layout": "flat", "reserveGB": 0, "concurrency": 2})
        urls = ["https://www.douyin.com/video/123", "https://www.kuaishou.com/short-video/42"]
        assert len(client.post("/api/tasks/download", json={"shareUrls": urls}).json()["tasks"]) == 2
        for _ in range(100):
            results = client.get("/api/tasks?status=today").json()
            if len(results["tasks"]) == 2:
                break
            time.sleep(0.05)
        assert results["counts"]["today"] == 2, client.get("/api/tasks").json()
    assert (media / "同名.mp4").read_bytes() == b"original"
    for name in ("同名 (2).mp4", "同名 (3).mp4"):
        assert (media / name).read_bytes() == video
    store = Store(tmp_path / "data", tmp_path / "keys")
    assert all(store.job(job["id"])["source"] is None for job in results["tasks"])
    store.close()


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.0.1", "169.254.169.254", "::1", "fd00::1", "224.0.0.1"])
def test_private_destinations_blocked(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(None, None, None, None, (ip, 443))])
    with httpx.Client(transport=PublicTransport(lambda: None)) as client, pytest.raises(MediaError):
        client.get("https://www.douyin.com/")


def test_pinned_ip_hostname_and_redirect(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(None, None, None, None, ("1.1.1.1", 443))])
    seen = []

    def request(self, req):
        seen.append((req.url.host, req.headers["host"], req.extensions.get("sni_hostname")))
        return httpx.Response(302, headers={"location": "https://other.invalid/"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", request)
    token = job_transport.set(lambda: PublicTransport(lambda: None))
    try:
        with client_for("douyin", "") as client, pytest.raises(MediaError):
            client.get("https://www.douyin.com/")
    finally:
        job_transport.reset(token)
    assert seen == [("1.1.1.1", "www.douyin.com", "www.douyin.com")]
