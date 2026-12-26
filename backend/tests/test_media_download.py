"""All inputs are local synthetic data; media requests are intercepted before networking."""

import asyncio
import io
import json
import subprocess
import wave
from functools import partial
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest

from cliplab_backend.config import settings
from cliplab_backend.schemas import CreateDownloadTaskRequest, MediaSource
from cliplab_backend.services.events import EventBus
from cliplab_backend.services.media_download import download_media
from cliplab_backend.services.media_web import MediaError
from cliplab_backend.services.resolver import ResolverService
from cliplab_backend.services.task_manager import TaskManager
from cliplab_backend.storage.db import Database, LogRepository, TaskRepository


def mock_http(monkeypatch, handle):
    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(handle)))


def picture(fmt: str, color: int):
    ok, encoded = cv2.imencode(fmt, np.full((16, 16, 3), color, np.uint8))
    assert ok
    return encoded.tobytes()


def silent_audio():
    out = io.BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes(1600))
    return out.getvalue()


def source(platform="xiaohongshu", **fields):
    return MediaSource(platform=platform, title="示例", shareUrl="https://xhslink.com/o/demo",
                       resolvedId="demo", author="test", duration=1, **fields)


def test_album_keeps_order_repeats_and_audio_without_leaking_cookie(monkeypatch, tmp_path):
    jpg, png, wav = picture(".jpg", 0), picture(".png", 128), silent_audio()
    requests = []

    def handle(request):
        requests.append((request.url.host, request.headers.get("Cookie")))
        if request.url.host == "www.xiaohongshu.com":
            return httpx.Response(302, headers={"location": "https://p.xhscdn.com/first"})
        if request.url.path == "/bad":
            return httpx.Response(200, html="<body>not a photo</body>")
        return httpx.Response(200, content={"/first": jpg, "/second": png, "/voice": wav}[request.url.path])

    mock_http(monkeypatch, handle)
    media = source(mediaType="gallery", imageUrls=[
        "https://www.xiaohongshu.com/photo", "https://p.xhscdn.com/bad", "https://p.xhscdn.com/first"
    ], imageBackups=[[], ["https://p.xhscdn.com/second"]], audioUrl="https://p.xhscdn.com/voice")
    progress = []
    result = download_media(media, str(tmp_path), progress.append, "example=sensitive")
    assert progress == sorted(set(progress)) and progress[-1] == 100
    assert requests[0][1] == "example=sensitive"
    assert all(value is None for host, value in requests if host.endswith("xhscdn.com"))
    assert result.audio_saved and not result.warning
    path = Path(result.path)
    assert {p.name: p.read_bytes() for p in path.iterdir()} == {
        "001.jpg": jpg, "002.png": png, "003.jpg": jpg, "audio.wav": wav,
    }
    result2 = download_media(media, str(tmp_path), lambda n: None, "")
    assert Path(result2.path).name == "示例 (2)"
    assert (path / "audio.wav").read_bytes() == wav


def test_no_audio_is_normal_but_an_unavailable_optional_track_leaves_a_warning(monkeypatch, tmp_path):
    def handle(request):
        if request.url.path == "/voice":
            return httpx.Response(404)
        return httpx.Response(200, content=picture(".webp", 1))

    mock_http(monkeypatch, handle)
    media = source(mediaType="gallery", imageUrls=["https://p.xhscdn.com/1"])
    result = download_media(media, str(tmp_path), lambda n: None, "")
    assert not result.warning and not result.audio_saved
    media.audioUrl = "https://p.xhscdn.com/voice"
    result = download_media(media, str(tmp_path), lambda n: None, "")
    assert "音频" in result.warning and not result.audio_saved
    assert [p.name for p in Path(result.path).iterdir()] == ["001.webp"]


@pytest.mark.parametrize("failure", ["html", "short", "redirect", "rate_limited"])
def test_incomplete_album_never_appears_finished(monkeypatch, tmp_path, failure):
    def handle(request):
        if request.url.path == "/ok":
            return httpx.Response(200, content=picture(".png", 128))
        if failure == "html":
            return httpx.Response(200, html="<html>Login required</html>")
        if failure == "short":
            return httpx.Response(200, content=picture(".png", 128), headers={"content-length": "99999"})
        if failure == "redirect":
            return httpx.Response(302, headers={"location": "https://localhost/secret"})
        return httpx.Response(429)

    mock_http(monkeypatch, handle)
    media = source(mediaType="gallery", imageUrls=["https://p.xhscdn.com/ok", "https://p.xhscdn.com/failed"])
    with pytest.raises(MediaError, match="第 2 张"):
        download_media(media, str(tmp_path), lambda n: None, "test=private")
    assert not list(tmp_path.iterdir())


def ffmpeg(*args):
    subprocess.run([settings.resolve_ffmpeg_path(), "-nostdin", "-v", "error", "-xerror", *args],
                   capture_output=True, check=True, timeout=30)


@pytest.fixture
def channels(tmp_path):
    video, track = tmp_path / "video.mp4", tmp_path / "track.m4a"
    ffmpeg("-f", "lavfi", "-i", "color=blue:s=64x64:r=10:d=0.6", "-an", "-c:v", "libx264", str(video))
    ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=0.6", "-vn", "-c:a", "aac", str(track))
    return video.read_bytes(), track.read_bytes()


def test_bilibili_two_tracks_are_remuxed_to_one_decodable_mp4(monkeypatch, tmp_path, channels):
    def handle(request):
        assert not request.headers.get("Cookie")
        return httpx.Response(200, content=channels[request.url.path == "/audio"])

    mock_http(monkeypatch, handle)
    folder = tmp_path / "合成 测试"
    media = source("bilibili", downloadUrl="https://a.bilivideo.com/video", audioUrl="https://a.bilivideo.com/audio")
    result = download_media(media, str(folder), lambda n: None, "fixture=b")
    assert result.audio_merged and [f.name for f in folder.iterdir()] == ["示例.mp4"]
    ffmpeg("-i", result.path, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")


def test_bilibili_missing_required_audio_leaves_no_silent_video(monkeypatch, tmp_path, channels):
    def handle(request):
        return httpx.Response(200, content=channels[0]) if request.url.path == "/video" else httpx.Response(403)

    mock_http(monkeypatch, handle)
    folder = tmp_path / "out"
    media = source("bilibili", downloadUrl="https://a.bilivideo.com/video", audioUrl="https://a.bilivideo.com/audio")
    with pytest.raises(MediaError):
        download_media(media, str(folder), lambda n: None, "")
    assert not list(folder.iterdir())


def test_bilibili_joins_all_segments_and_handles_unicode_paths(monkeypatch, tmp_path, channels):
    mock_http(monkeypatch, lambda request: httpx.Response(200, content=channels[0]))
    parts = ["https://a.bilivideo.com/1", "https://a.bilivideo.com/2"]
    media = source("bilibili", downloadUrl=parts[0], videoSegments=parts)
    result = download_media(media, str(tmp_path / "视频"), lambda n: None, "")
    ffmpeg("-i", result.path, "-map", "0:v:0", "-f", "null", "-")
    capture = cv2.VideoCapture(str(result.path))
    try:
        assert capture.get(cv2.CAP_PROP_FRAME_COUNT) == 12
    finally:
        capture.release()


@pytest.mark.parametrize(("platform", "host"), [("xiaohongshu", "snsv.xhscdn.com"), ("tiktok", "v.tiktokcdn.com")])
def test_plain_video_preserves_source_bytes(monkeypatch, tmp_path, channels, platform, host):
    def receive(request):
        assert request.headers.get("cookie") is None
        return httpx.Response(200, content=channels[0])

    mock_http(monkeypatch, receive)
    media = source(platform, downloadUrl="https://" + host + "/movie")
    media.title = "CON"
    result = download_media(media, str(tmp_path / "out"), lambda n: None, "test=private")
    assert Path(result.path).stem.upper() != "CON" and Path(result.path).read_bytes() == channels[0]


def test_end_to_end_task_keeps_only_safe_metadata_and_signals_audio_failure(monkeypatch, tmp_path):
    unique = "ephemeral-value-for-fixture"
    note = {"noteId": "abc", "title": "游记", "type": "normal",
            "imageList": [{"url": "https://p.xhscdn.com/photo?signature=" + unique}],
            "audio": {"url": "https://p.xhscdn.com/track?signature=" + unique}}
    page = "<script>window.__INITIAL_STATE__=" + json.dumps(
        {"note": {"noteDetailMap": {"abc": {"note": note}}}}) + "</script>"

    def handle(request):
        if request.url.host == "www.xiaohongshu.com":
            assert request.headers.get("Cookie") == "example=" + unique
            assert request.url.params["xsec_token"] == unique
            return httpx.Response(200, text=page)
        assert not request.headers.get("Cookie")
        if request.url.path == "/track":
            return httpx.Response(404)
        return httpx.Response(200, content=picture(".jpg", 200))

    mock_http(monkeypatch, handle)

    async def run():
        db = Database(tmp_path / "jobs.sqlite3")
        service = ResolverService()
        manager = TaskManager(TaskRepository(db), LogRepository(db), EventBus(), service, None, None)
        await manager.start()
        try:
            request = CreateDownloadTaskRequest(
                shareUrl="https://www.xiaohongshu.com/explore/abc?xsec_token=" + unique,
                xiaohongshuCookie="example=" + unique, bilibiliCookie="unused=1", outputDirectory=str(tmp_path),
            )
            job = await manager.create_download_task(request)
            assert not request.bilibiliCookie
            await asyncio.wait_for(manager.queue.join(), timeout=10)
            saved = manager.repository.get(job.id)
            assert saved.status == "succeeded" and saved.progress == 100
            assert saved.metadata["imageCount"] == 1 and saved.metadata["mediaType"] == "gallery"
            assert saved.metadata["warnings"] and not saved.metadata["audioSaved"]
            assert (Path(saved.outputPath) / "001.jpg").is_file()
            assert not request.xiaohongshuCookie and unique not in request.shareUrl
            assert unique not in saved.model_dump_json()
            assert all(unique not in log.model_dump_json() for log in manager.log_repository.list())
        finally:
            await manager.stop()
            service.close()

    asyncio.run(run())
