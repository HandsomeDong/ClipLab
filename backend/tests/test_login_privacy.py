from functools import partial
from io import BytesIO
from unittest.mock import Mock
from urllib.request import HTTPRedirectHandler

import httpx
import pytest
from fastapi.testclient import TestClient

from cliplab_backend.main import app, task_manager
from cliplab_backend.services.douyin import DouyinDownloader, DouyinResolver
from cliplab_backend.services.kuaishou import KuaishouDownloader, KuaishouResolver
from cliplab_backend.services.resolver import ResolverService, detect_platform, extract_share_url


def test_platform_is_selected_from_the_hostname_only():
    assert detect_platform("https://v.douyin.com/video/1") == "douyin"
    assert detect_platform("https://WWW.KUAISHOU.COM/short-video/abc") == "kuaishou"
    for url in (
        "https://www.kuaishou.com.example.org/", "http://notdouyin.com/",
        "https://other.org/?redirect=https://www.douyin.com/video/1",
        "https://douyin.com@other.org", "https://user@douyin.com",
        "file://kuaishou.com", "https://douyin.com:8080", "https://[invalid/",
    ):
        assert detect_platform(url) == "unknown"
    text = "分享 https://notkuaishou.com/a https://v.douyin.com/sample/。"
    assert extract_share_url(text) == "https://v.douyin.com/sample/"
    assert extract_share_url(r"分享 https\://v.douyin.com/sample/") == "https://v.douyin.com/sample/"


def test_douyin_cookie_is_scoped_to_the_initial_share_page(monkeypatch):
    def get_page(request, timeout):
        assert request.full_url == "https://www.iesdouyin.com/share/video/42/"
        assert request.get_header("Cookie") == "sample=one"
        redirected = HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://example.org/"
        )
        assert not redirected.has_header("Cookie")
        return BytesIO(b"<html></html>")

    monkeypatch.setattr("urllib.request.urlopen", get_page)
    resolver = DouyinResolver()
    try:
        assert resolver.resolve_video("https://www.douyin.com/video/42", "sample=one") is None
    finally:
        resolver.close()


def test_douyin_visibility_failure_does_not_suggest_broken_cookie(monkeypatch):
    page = (b'<script>window._ROUTER_DATA = {"loaderData":{"video_(id)/page":{"videoInfoRes":'
            b'{"item_list":[],"filter_list":[{"filter_reason":"status_audit_self_see"}]}}}}</script>')
    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **kwargs: BytesIO(page))
    service = ResolverService()
    try:
        for cookie in ("", "sample=one"):
            with pytest.raises(ValueError, match="可见范围"):
                service.resolve("https://www.douyin.com/video/42", cookie)
    finally:
        service.close()


def test_kuaishou_login_applies_to_short_and_detail_pages_but_not_other_sites_or_lan(monkeypatch):
    requests = []

    def receive(request):
        requests.append((str(request.url), request.headers.get("cookie")))
        if request.url.host == "v.kuaishou.com":
            return httpx.Response(302, headers={"Location": "https://www.chenzhongtech.com/fw/photo/abc"})
        if request.url.host == "www.kuaishou.com" and "cookie" in request.headers:
            return httpx.Response(302, headers={"Location": "https://example.org/", "Set-Cookie": "response=test"})
        return httpx.Response(200, text="<html></html>")

    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(receive)))
    resolver = KuaishouResolver()
    try:
        resolver.resolve_video("https://v.kuaishou.com/example/", "sample=two")
        resolver.resolve_video("https://www.kuaishou.com/short-video/abc")
        assert requests == [
            ("https://v.kuaishou.com/example/", "sample=two"),
            ("https://www.chenzhongtech.com/fw/photo/abc", None),
            ("https://www.kuaishou.com/short-video/abc", "sample=two"),
            ("https://example.org/", None),
            ("https://www.kuaishou.com/short-video/abc", None),
        ]
    finally:
        resolver.close()


def test_douyin_downloader_passes_scoped_cookies_on_stdin_only(monkeypatch, tmp_path):
    run = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr("subprocess.run", run)
    downloader = DouyinDownloader()
    url = "https://aweme.snssdk.com/aweme/v1/play/"
    downloader.download(url, str(tmp_path / "test.mp4"), cookie="sample=one; another=value==")
    args, kwargs = run.call_args
    assert "--cookie" in args[0] and args[0][args[0].index("--cookie") + 1] == "-"
    assert "sample" not in str(args)
    assert "aweme.snssdk.com\tFALSE\t/\tTRUE\t0\tsample\tone\n" in kwargs["input"]
    assert ".douyinvod.com\tTRUE\t/\tTRUE\t0\tanother\tvalue==\n" in kwargs["input"]
    assert "kuaishou" not in kwargs["input"]
    with pytest.raises(ValueError):
        downloader.download(url, str(tmp_path / "test.mp4"), cookie="sample=invalid\nheader")
    downloader.download(url, str(tmp_path / "test.mp4"))
    assert "--cookie" not in run.call_args.args[0] and run.call_args.kwargs["input"] is None


def test_kuaishou_download_requires_cookie_and_rechecks_redirect_hosts(monkeypatch, tmp_path):
    requests = []

    def receive(request):
        cookie = request.headers.get("cookie")
        requests.append((request.url.host, cookie))
        if request.url.host == "www.kuaishou.com":
            return httpx.Response(302, headers={"Location": "https://v.kwaicdn.com/clip"})
        if request.url.host == "v.kwaicdn.com":
            if cookie != "sample=two":
                return httpx.Response(403)
            return httpx.Response(302, headers={"Location": "https://v.kwaicdn.com.example.org/clip"})
        if request.url.host == "v.kwaicdn.com.example.org":
            return httpx.Response(302, headers={"Location": "http://other.kwaicdn.com/file"})
        return httpx.Response(200, content=b"fixture")

    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(receive)))
    downloader = KuaishouDownloader()
    try:
        url = "https://www.kuaishou.com/media"
        output = tmp_path / "test.mp4"
        with pytest.raises(httpx.HTTPStatusError) as failure:
            downloader.download(url, str(output))
        assert failure.value.response.status_code == 403
        downloader.download(url, str(output), cookie="sample=two")
        assert output.read_bytes() == b"fixture"
        assert requests == [
            ("www.kuaishou.com", None), ("v.kwaicdn.com", None),
            ("www.kuaishou.com", "sample=two"), ("v.kwaicdn.com", "sample=two"),
            ("v.kwaicdn.com.example.org", None), ("other.kwaicdn.com", None),
        ]
    finally:
        downloader.close()


def test_resolver_does_not_record_sensitive_transport_errors(monkeypatch):
    resolver = ResolverService()
    try:
        mock = Mock(side_effect=ValueError("invalid request header: sample=private"))
        monkeypatch.setattr(resolver.douyin, "resolve_video", mock)
        with pytest.raises(ValueError) as exc:
            resolver.resolve("https://www.douyin.com/video/42", "sample=private", "other=platform")
        mock.assert_called_once_with("https://www.douyin.com/video/42", "sample=private")
        assert "private" not in str(exc.value)
    finally:
        resolver.close()


def test_batch_keeps_only_matching_cookie_per_task_and_omits_it_from_history(monkeypatch):
    queued = []

    async def enqueue(task, payload):
        queued.append(payload)

    monkeypatch.setattr(task_manager, "_enqueue", enqueue)
    client = TestClient(app)
    response = client.post("/api/tasks/download/batch", json={
        "shareUrls": ["抖音 https://v.douyin.com/1/", "快手 https://v.kuaishou.com/2/", "https://example.org"],
        "douyinCookie": "sample=one", "kuaishouCookie": "sample=two", "outputDirectory": "test",
    })
    assert response.status_code == 200
    assert [(p.douyinCookie, p.kuaishouCookie) for p in queued] == [("sample=one", ""), ("", "sample=two"), ("", "")]
    assert "sample=" not in response.text
    assert "sample=" not in client.get("/api/logs").text
