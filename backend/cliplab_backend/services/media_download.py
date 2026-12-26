"""Download single works atomically. Only local, fixed file names are passed to FFmpeg."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from cliplab_backend.config import settings
from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.download_utils import sanitize_title, unique_path
from cliplab_backend.services.media_web import MediaError, client_for

Progress = Callable[[int], None]


@dataclass(frozen=True)
class DownloadResult:
    path: str
    audio_saved: bool = False
    audio_merged: bool = False
    warning: str | None = None


def _extension(header: bytes, kind: str) -> str:
    # Do not save login pages, JSON errors or expired-link HTML as media.
    brand = header[8:12] if header[4:8] == b"ftyp" else None
    if kind == "image":
        if header.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png"
        if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
            return ".webp"
        if header.startswith((b"GIF87a", b"GIF89a")):
            return ".gif"
        if brand in (b"avif", b"avis"):
            return ".avif"
        if brand in (b"heic", b"heix", b"mif1", b"msf1"):
            return ".heic"
    elif kind == "audio":
        if header.startswith(b"RIFF") and header[8:12] == b"WAVE":
            return ".wav"
        if header.startswith(b"OggS"):
            return ".ogg"
        if header.startswith(b"fLaC"):
            return ".flac"
        if header.startswith((b"\xff\xf1", b"\xff\xf9")):
            return ".aac"
        if header.startswith(b"ID3") or (len(header) >= 2 and header[0] == 255 and header[1] & 224 == 224):
            return ".mp3"
        if brand:
            return ".m4a"
    elif kind == "video":
        if header.startswith(b"FLV"):
            return ".flv"
        if brand or header[4:8] in (b"styp", b"moov", b"mdat", b"free"):
            return ".mp4"
    raise MediaError("返回的文件不是可用的媒体，链接可能已失效。")


def _fetch(client: httpx.Client, choices: list[str], base: Path, kind: str,
           report: Callable[[float], None]) -> Path:
    partial = base.with_suffix(".part")
    for url in dict.fromkeys(choices):
        try:
            with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                response.raise_for_status()
                size = int(response.headers.get("Content-Length") or 0)
                downloaded = 0
                with partial.open("wb") as output:
                    for block in response.iter_bytes(chunk_size=256 * 1024):
                        if not downloaded:
                            extension = _extension(block[:32], kind)
                        output.write(block)
                        downloaded += len(block)
                        if size:
                            report(min(1.0, downloaded / size))
                if not downloaded or (size and downloaded != size):
                    continue
                full_range = f"bytes 0-{downloaded - 1}/{downloaded}"
                if response.status_code == 206 and response.headers.get("Content-Range") != full_range:
                    continue
                path = partial.rename(base.with_suffix(extension))
                report(1.0)
                return path
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (401, 403, 429):
                raise MediaError("平台要求登录或稍后重试。") from None
        except (MediaError, httpx.HTTPError, httpx.InvalidURL):
            continue
        finally:
            partial.unlink(missing_ok=True)
    raise MediaError("无法获取完整的媒体文件，请检查登录状态或重新复制分享链接。")


def _ffmpeg(folder: Path, videos: list[Path], audio: Path | None) -> Path:
    target = folder / "result.mp4"
    args = [settings.resolve_ffmpeg_path(), "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
            "-protocol_whitelist", "file"]
    if len(videos) > 1:
        listing = folder / "segments.txt"
        listing.write_text("".join(f"file '{part.name}'\n" for part in videos), encoding="ascii")
        args.extend(["-f", "concat", "-safe", "1", "-i", listing.name])
    else:
        args.extend(["-i", videos[0].name])
    if audio:
        args.extend(["-protocol_whitelist", "file", "-i", audio.name])
    args.extend(["-map", "0:v:0", "-map", "1:a:0" if audio else "0:a:0?",
                 "-c", "copy", "-movflags", "+faststart", target.name])
    try:
        subprocess.run(args, cwd=folder, check=True, capture_output=True, timeout=1800,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise MediaError("视频封装失败，请检查 FFmpeg 和剩余磁盘空间。") from None
    if not target.is_file() or not target.stat().st_size:
        raise MediaError("没有生成完整视频文件。")
    return target


def _save_gallery(client: httpx.Client, media: MediaSource, folder: Path, stem: str,
                  progress: Progress) -> DownloadResult:
    album = folder / "album"
    album.mkdir()
    total = len(media.imageUrls) + int(bool(media.audioUrl))
    if not media.imageUrls:
        raise MediaError("图文中没有可用的图片。")
    for i, url in enumerate(media.imageUrls):
        backups = media.imageBackups[i] if i < len(media.imageBackups) else []
        try:
            _fetch(client, [url, *backups], album / f"{i + 1:03d}", "image",
                   lambda fraction: progress(10 + int(87 * (i + fraction) / total)))
        except MediaError:
            raise MediaError(f"第 {i + 1} 张图片下载失败，未保留不完整的图集，请稍后重试。") from None
    audio_saved = False
    warning = None
    if media.audioUrl:
        try:
            _fetch(client, [media.audioUrl, *media.audioBackups], album / "audio", "audio",
                   lambda fraction: progress(10 + int(87 * (total - 1 + fraction) / total)))
            audio_saved = True
        except MediaError:
            warning = "图片已全部保存，配套音频不可用或下载失败。"
    destination = unique_path(folder.parent, stem)
    album.rename(destination)
    return DownloadResult(str(destination), audio_saved=audio_saved, warning=warning)


def _save_video(client: httpx.Client, media: MediaSource, folder: Path, stem: str,
                progress: Progress) -> DownloadResult:
    if not media.downloadUrl:
        raise MediaError("没有可用的视频地址。")
    sources = media.videoSegments or [media.downloadUrl]
    end = 81 if media.audioUrl else 94
    parts = []
    for i, source in enumerate(sources):
        choices = [source, *media.videoBackups] if not i else [source]
        parts.append(_fetch(client, choices, folder / f"video{i:03d}", "video",
                            lambda fraction: progress(10 + int((end - 10) * (i + fraction) / len(sources)))))
    audio = None
    if media.audioUrl:
        audio = _fetch(client, [media.audioUrl, *media.audioBackups], folder / "audio", "audio",
                       lambda fraction: progress(81 + int(13 * fraction)))
    progress(95)
    if media.platform == "bilibili" or audio or len(parts) > 1 or parts[0].suffix != ".mp4":
        result = _ffmpeg(folder, parts, audio)
    else:
        result = parts[0]
    destination = unique_path(folder.parent, stem, ".mp4")
    result.rename(destination)
    return DownloadResult(str(destination), audio_merged=audio is not None)


def download_media(media: MediaSource, output_dir: str, progress: Progress, cookie: str) -> DownloadResult:
    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)
    stem = sanitize_title(media.title) or sanitize_title(f"{media.platform}_{media.resolvedId}") or "作品"
    last = 9

    def report(value: int) -> None:
        nonlocal last
        if value > last:
            last = value
            progress(value)

    with tempfile.TemporaryDirectory(dir=base, prefix=".cliplab-") as tmp, \
            client_for(media.platform, cookie, media=True) as client:
        save = _save_gallery if media.mediaType == "gallery" else _save_video
        result = save(client, media, Path(tmp), stem, report)
    report(100)
    return result
