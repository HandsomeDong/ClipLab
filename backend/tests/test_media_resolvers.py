"""Synthetic examples only. No live accounts, signed URLs or external requests."""

import json
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from cliplab_backend.main import app, task_manager
from cliplab_backend.services.bilibili import BilibiliResolver
from cliplab_backend.services.douyin import DouyinResolver
from cliplab_backend.services.kuaishou import KuaishouResolver
from cliplab_backend.services.media_web import (
    MediaError, client_for, detect_platform, display_link, extract_share_url, page_data,
)
from cliplab_backend.services.tiktok import TikTokResolver
from cliplab_backend.services.xiaohongshu import XiaohongshuResolver


def state(name, obj):
    return f"<script>window.{name} = {json.dumps(obj)}; window.after = 1</script>"


def script(name, obj):
    return f'<script type="application/json" id="{name}">{json.dumps(obj)}</script>'


def transport(monkeypatch, receive):
    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(receive)))


@pytest.mark.parametrize(("host", "platform"), [
    ("xhslink.com", "xiaohongshu"), ("www.xiaohongshu.com", "xiaohongshu"),
    ("b23.tv", "bilibili"), ("m.bilibili.com", "bilibili"), ("bili2233.cn", "bilibili"),
    ("vm.tiktok.com", "tiktok"), ("vt.tiktok.com", "tiktok"), ("www.tiktok.com", "tiktok"),
    ("www.iesdouyin.com", "douyin"), ("v.m.chenzhongtech.com", "kuaishou"),
])
def test_new_share_urls(host, platform):
    url = f"https://{host}/post"
    assert extract_share_url(f"链接 https://fake.invalid/ " + url.replace(":", r"\:") + "。") == url
    assert detect_platform(url) == platform
    assert detect_platform(f"https://{host}.example.org/post") == "unknown"
    assert detect_platform(f"https://example.org@{host}/post") == "unknown"


def test_queries_do_not_belong_in_history():
    assert display_link("笔记 https://xhslink.com/o/test?token=sensitive#private") == "https://xhslink.com/o/test"
    assert display_link("https://b23.tv/id?from=sensitive&p=3#private") == "https://b23.tv/id?p=3"
    assert display_link("https://b23.tv/id?p=private") == "https://b23.tv/id"
    assert "private" not in display_link("https://user:private@b23.tv/id")


def test_douyin_note_with_audio_only_play_addr():
    item = {"aweme_id": "1", "desc": "图集", "images": [
        {"url_list": ["https://a.douyinpic.com/a", "https://b.douyinpic.com/a"]},
        {"url_list": ["https://a.douyinpic.com/b"]},
    ], "video": {"play_addr": {"uri": "https://a.douyinstatic.com/track"}}}
    html = state("_ROUTER_DATA", {"loaderData": {"note_(id)/page": {"videoInfoRes": {"item_list": [item]}}}})
    resolver = DouyinResolver()
    try:
        media = resolver.parse_post(html, "https://www.douyin.com/note/1", "1")
        assert media.mediaType == "gallery" and not media.downloadUrl
        assert media.imageUrls == ["https://a.douyinpic.com/a", "https://a.douyinpic.com/b"]
        assert media.imageBackups[0] == ["https://b.douyinpic.com/a"]
        assert media.audioUrl == "https://a.douyinstatic.com/track"
    finally:
        resolver.close()


def test_signed_in_douyin_short_link_and_anonymous_followup_stay_separate(monkeypatch):
    requests = []
    item = {"aweme_id": "1", "images": [{"url_list": ["https://a.douyinpic.com/image"]}]}
    page = state("_ROUTER_DATA", {"loaderData": {"note_(id)/page": {"videoInfoRes": {"item_list": [item]}}}})

    def receive(request):
        requests.append((request.url.host, request.headers.get("cookie")))
        if request.url.host == "v.douyin.com":
            return httpx.Response(302, headers={"location": "https://www.iesdouyin.com/share/note/1/"})
        return httpx.Response(200, text=page)

    transport(monkeypatch, receive)
    resolver = DouyinResolver()
    try:
        for credential in ("test=d", ""):
            media = resolver.resolve_video("https://v.douyin.com/demo/", credential)
            assert media.imageUrls == ["https://a.douyinpic.com/image"] and not media.audioUrl
        assert requests == [("v.douyin.com", "test=d"), ("www.iesdouyin.com", "test=d"),
                            ("v.douyin.com", None), ("www.iesdouyin.com", None)]
    finally:
        resolver.close()


def test_kuaishou_prefers_the_short_link_landing_page_and_preserves_order(monkeypatch):
    seen = []
    atlas = {"cdn": ["a.yximgs.com", "b.yximgs.com"], "list": ["3.jpg", "1.jpg", "3.jpg"],
             "music": "/track", "musicCdnList": [{"cdn": "a.kwimgs.com"}]}
    page = state("INIT_STATE", {"share-key": {"photo": {"caption": "图文", "photoType": "ATLAS"}, "atlas": atlas}})

    def receive(request):
        seen.append((request.url.host, request.headers.get("Cookie")))
        if request.url.host == "v.kuaishou.com":
            return httpx.Response(302, headers={"location": "https://v.m.chenzhongtech.cn/fw/photo/abc"})
        return httpx.Response(200, text=page)

    transport(monkeypatch, receive)
    resolver = KuaishouResolver()
    try:
        media = resolver.resolve_video("https://v.kuaishou.com/share", "test=k")
        assert seen == [("v.kuaishou.com", "test=k"), ("v.m.chenzhongtech.cn", None)]
        assert media.mediaType == "gallery" and len(media.imageUrls) == 3
        assert [u.rsplit("/", 1)[-1] for u in media.imageUrls] == ["3.jpg", "1.jpg", "3.jpg"]
        assert media.audioUrl == "https://a.kwimgs.com/track"
    finally:
        resolver.close()


def test_kuaishou_desktop_atlas_and_legacy_video_fallback():
    resolver = KuaishouResolver()
    try:
        html = state("__APOLLO_STATE__", {"defaultClient": {"VisionVideoDetailPhoto:abc": {
            "ext_params": json.dumps({"atlas": {"cdn": ["a.yximgs.com"], "list": ["1.jpg"]}})
        }}})
        media = resolver.parse_post(html, "https://www.kuaishou.com/short-video/abc", "abc")
        assert media.imageUrls == ["https://a.yximgs.com/1.jpg"] and media.audioUrl is None
        old = resolver.parse_web_page('{"url":"https://a.kwaicdn.com/movie.mp4?pkey=fake"}', "abc")
        assert old.download_url.endswith("movie.mp4?pkey=fake")
    finally:
        resolver.close()


def test_xhs_redirect_keeps_query_and_scopes_login(monkeypatch):
    seen = []
    note = {"noteId": "a", "type": "normal", "title": "undefined", "imageList": [
        {"urlDefault": "http://p.xhscdn.com/one"}, {"infoList": [{"url": "//p.xhscdn.com/two"}]}],
        "music": {"playUrl": "https://audio.xhscdn.com/a"}}
    page = state("__INITIAL_STATE__", {"unrelated": None, "note": {"noteDetailMap": {
        "other": {"note": {"title": "not this"}}, "a": {"note": note}}}}).replace("null", "undefined")

    def receive(request):
        seen.append((request.url.host, request.headers.get("cookie"), request.url.params.get("xsec_token")))
        if request.url.host == "xhslink.com":
            return httpx.Response(302, headers={"location": "https://www.xiaohongshu.com/explore/a?xsec_token=fake"})
        return httpx.Response(200, text=page)

    transport(monkeypatch, receive)
    media = XiaohongshuResolver().resolve_video("https://xhslink.com/o/demo", "test=x")
    assert seen == [("xhslink.com", None, None), ("www.xiaohongshu.com", "test=x", "fake")]
    assert media.title == "undefined" and media.mediaType == "gallery"
    assert media.imageUrls == ["https://p.xhscdn.com/one", "https://p.xhscdn.com/two"]
    assert media.audioUrl == "https://audio.xhscdn.com/a"


def test_signed_in_xhs_state_handles_empty_js_collections_without_evaluating_code():
    # Signed-in pages include empty JS collections in otherwise unrelated fields.
    title = 'The text "undefined", new Map([]) and new Set([]) is part of my caption'
    note = {"noteId": "a", "title": title, "imageList": [{"urlDefault": "https://p.xhscdn.com/a"}]}
    page = state("__INITIAL_STATE__", {
        "user": {"loggedIn": True}, "store": ["$map", "$set", None],
        "note": {"noteDetailMap": {"a:detail": {"note": note}, "another": {"note": {"noteId": "b"}}}},
    }).replace('"$map"', "new Map([])").replace('"$set"', "new Set([])").replace("null", "undefined")
    assert page_data(page, "__INITIAL_STATE__")["store"] == [{}, [], None]
    media = XiaohongshuResolver.parse_post(page, "https://www.xiaohongshu.com/explore/a", "a")
    assert media.title == title and media.imageUrls == ["https://p.xhscdn.com/a"]
    assert not page_data(page.replace("new Map([])", "sideEffect()"), "__INITIAL_STATE__")


def test_xhs_error_distinguishes_changed_markup_from_unavailable_post():
    url = "https://www.xiaohongshu.com/explore/demo"
    with pytest.raises(MediaError, match="页面格式"):
        XiaohongshuResolver.parse_post("<script>window.__INITIAL_STATE__=unknown()</script>", url, "demo")
    with pytest.raises(MediaError, match="已登录，但"):
        XiaohongshuResolver.parse_post(state("__INITIAL_STATE__", {"user": {"loggedIn": True}}), url, "demo")


def test_xhs_video_cover_is_not_an_album():
    note = {"noteId": "a", "type": "video", "imageList": [{"url": "https://a.xhscdn.com/cover"}],
            "video": {"media": {"stream": {"h264": [
                {"height": 480, "masterUrl": "https://a.xhscdn.com/low"},
                {"height": 1080, "masterUrl": "https://a.xhscdn.com/high"}
            ]}}}}
    page = state("__INITIAL_STATE__", {"noteData": {"data": {"noteData": note}}})
    media = XiaohongshuResolver.parse_post(page, "https://www.xiaohongshu.com/explore/a", "a")
    assert media.mediaType == "video" and media.downloadUrl.endswith("/high") and not media.imageUrls
    with pytest.raises(MediaError):
        XiaohongshuResolver.parse_post(page, "https://www.xiaohongshu.com/explore/b", "b")


def test_tiktok_rehydration_and_photo_legacy():
    detail = {"id": "22", "author": {"nickname": "fixture"},
              "video": {"downloadAddr": "https://v.tiktokcdn.com/file", "playAddr": "https://v.tiktok.com/b"}}
    page = script("__UNIVERSAL_DATA_FOR_REHYDRATION__", {
        "__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": detail}}}})
    media = TikTokResolver.parse_post(page, "https://www.tiktok.com/@demo/video/22", "22")
    assert media.downloadUrl.endswith("/file") and media.videoBackups == ["https://v.tiktok.com/b"]
    post = {"imagePost": {"images": [{"imageURL": {"urlList": ["https://p.tiktokcdn.com/a"]}}]}}
    page = script("SIGI_STATE", {"ItemModule": {"22": post}})
    photos = TikTokResolver.parse_post(page, "https://www.tiktok.com/@demo/photo/22", "22")
    assert photos.mediaType == "gallery" and not photos.audioUrl
    with pytest.raises(MediaError):
        TikTokResolver.parse_post(page, "https://www.tiktok.com/@demo/photo/23", "23")
    detail["allowDownload"] = False
    with pytest.raises(MediaError, match="不允许"):
        TikTokResolver.parse_post(script("SIGI_STATE", {"ItemModule": {"22": detail}}), "url", "22")


def test_bilibili_preserves_requested_part_and_selects_full_tracks(monkeypatch):
    calls = []
    info = {"title": "demo", "pages": [{"cid": 11}, {"cid": 22, "part": "第二课"}]}
    html = state("__INITIAL_STATE__", {"videoData": info, "p": 1})
    html += state("__playinfo__", {"data": {"durl": [{"url": "https://a.bilivideo.com/first"}]}})
    dash = {"video": [{"height": 480, "base_url": "https://a.bilivideo.com/low"},
                      {"height": 720, "baseUrl": "https://a.bilivideo.com/high"}],
            "audio": [{"base_url": "https://a.bilivideo.com/sound"}]}

    def receive(request):
        calls.append((request.url.host, request.headers.get("cookie")))
        if request.url.host == "b23.tv":
            return httpx.Response(302, headers={"location": "https://www.bilibili.com/video/BVfixture/"})
        if request.url.host == "api.bilibili.com":
            assert request.url.params["cid"] == "22"
            return httpx.Response(200, json={"code": 0, "data": {"dash": dash}})
        return httpx.Response(200, text=html)

    transport(monkeypatch, receive)
    resolver = BilibiliResolver()
    media = resolver.resolve_video("https://b23.tv/fixture?p=2", "test=b")
    assert calls == [("b23.tv", None), ("www.bilibili.com", "test=b"), ("api.bilibili.com", "test=b")]
    assert media.title.startswith("P02") and media.downloadUrl.endswith("/high") and media.audioUrl.endswith("/sound")
    with pytest.raises(MediaError, match="分 P"):
        resolver.resolve_video("https://b23.tv/fixture?p=3")


def test_bilibili_never_saves_a_paid_preview():
    with pytest.raises(MediaError, match="试看"):
        BilibiliResolver.build_media("url", "av42", {}, {}, 1, {"is_preview": True, "durl": [{"url": "url"}]})
    data = {"durl": [{"url": "https://a.bilivideo.com/a"}, {"url": "https://a.bilivideo.com/b"}]}
    media = BilibiliResolver.build_media("url", "av42", {}, {}, 1, data)
    assert len(media.videoSegments) == 2 and media.videoSegments[0] == media.downloadUrl


@pytest.mark.parametrize("target", [
    "http://www.tiktok.com/a", "https://www.tiktok.com:8080/a", "https://tiktok.com.invalid/",
    "https://other@www.tiktok.com/a", "https://127.0.0.1/local", "https://a.xhscdn.com/file",
])
def test_unrelated_redirects_stop_before_transmission(monkeypatch, target):
    requests = []

    def receive(request):
        requests.append(request.url.host)
        return httpx.Response(302, headers={"location": target})

    transport(monkeypatch, receive)
    with client_for("tiktok", "test=t", media=True) as client:
        with pytest.raises(MediaError):
            client.get("https://www.tiktok.com/post")
    assert requests == ["www.tiktok.com"]


def test_five_platform_batch_has_one_login_per_task_and_no_share_tokens(monkeypatch):
    queued = []

    async def enqueue(task, payload):
        queued.append(payload)

    monkeypatch.setattr(task_manager, "_enqueue", enqueue)
    sources = {"douyin": "v.douyin.com", "kuaishou": "v.kuaishou.com", "xiaohongshu": "xhslink.com",
               "bilibili": "b23.tv", "tiktok": "vt.tiktok.com"}
    client = TestClient(app)
    response = client.post("/api/tasks/download/batch", json={
        "shareUrls": [f"https://{host}/abc?test=hidden" for host in sources.values()],
        **{key + "Cookie": "fictional=" + key for key in sources}, "outputDirectory": "test",
    })
    assert response.status_code == 200 and len(queued) == 5
    for key, task in zip(sources, queued):
        assert task.cookie_for(key) == "fictional=" + key
        assert all(not task.cookie_for(other) for other in sources if other != key)
        assert "fictional=" not in repr(task)
    assert "fictional=" not in response.text and "hidden" not in response.text
