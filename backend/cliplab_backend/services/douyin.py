from __future__ import annotations

import re
import subprocess
import urllib.request
from pathlib import Path

from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.media_web import MediaError, client_for, gallery, job_transport, page_data, urls


class DouyinVisibilityError(ValueError):
    def __init__(self):
        super().__init__("抖音限制了这条作品的可见范围。请先在抖音中确认能否观看，或稍后重试。")


class DouyinResolver:
    SHORT_URL_PATTERN = re.compile(r"https?://v\.douyin\.com/[^/\s]+", re.I)
    DETAIL_URL_PATTERN = re.compile(
        r"https?://(?:www\.|m\.)?(?:ies)?douyin\.com/(?:share/)?(video|note|slides)/(\d+)", re.I
    )
    MOBILE_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1"
        ),
        "Referer": "https://www.douyin.com/",
    }

    def __init__(self) -> None:
        self.client = client_for("douyin", "")

    def close(self) -> None:
        self.client.close()

    def resolve_video(self, url: str, cookie: str = "") -> MediaSource | None:
        match = self.DETAIL_URL_PATTERN.match(url)
        if self.SHORT_URL_PATTERN.match(url):
            if cookie:
                with client_for("douyin", cookie) as client:
                    response = client.get(url, headers=self.MOBILE_HEADERS)
            else:
                response = self.client.get(url, headers=self.MOBILE_HEADERS)
            response.raise_for_status()
            for page in [response, *reversed(response.history)]:
                match = self.DETAIL_URL_PATTERN.match(str(page.url))
                if match:
                    break
            if match:
                media = self.parse_post(response.text, url, match[2])
                if media:
                    return media
        if not match:
            return None

        kind = "video" if match[1].lower() == "video" else "note"
        aweme_id = match[2]
        detail = f"https://www.iesdouyin.com/share/{kind}/{aweme_id}/"
        if job_transport.get():
            with client_for("douyin", cookie) as client:
                if cookie:
                    # Try the authenticated first-party host. The public share
                    # domain is outside the web account's cookie scope.
                    first = client.get(f"https://www.douyin.com/share/{kind}/{aweme_id}/", headers=self.MOBILE_HEADERS)
                    if first.is_success and b"_ROUTER_DATA" in first.content:
                        return self.parse_post(first.text, url, aweme_id)
                response = client.get(detail, headers=self.MOBILE_HEADERS)
                response.raise_for_status()
                return self.parse_post(response.text, url, aweme_id)
        request = urllib.request.Request(detail, headers=self.MOBILE_HEADERS)
        if cookie:
            request.add_unredirected_header("Cookie", cookie)
        with urllib.request.urlopen(request, timeout=20) as response:
            html = response.read().decode("utf-8", errors="ignore")
        return self.parse_post(html, url, aweme_id)

    def parse_post(self, html: str, url: str, aweme_id: str) -> MediaSource | None:
        loaders = page_data(html, "_ROUTER_DATA").get("loaderData") or {}
        result = next((data["videoInfoRes"] for data in loaders.values()
                       if isinstance(data, dict) and data.get("videoInfoRes")), {})
        if any(f.get("filter_reason") == "status_audit_self_see" for f in result.get("filter_list") or []
               if isinstance(f, dict)):
            raise DouyinVisibilityError()
        item = next((i for i in result.get("item_list") or [] if str(i.get("aweme_id", aweme_id)) == aweme_id), None)
        if not item:
            return None

        video = item.get("video") or {}
        play_addr = video.get("play_addr") or {}
        images = item.get("images") or (item.get("image_post_info") or {}).get("images")
        details = dict(
            platform="douyin", shareUrl=url, resolvedId=aweme_id,
            title=item.get("desc") or f"抖音作品_{aweme_id}",
            author=(item.get("author") or {}).get("nickname") or "Unknown",
            duration=(video.get("duration") or 0) / 1000,
        )
        if images:
            pictures = [urls(pic.get("url_list"), pic.get("display_image"), pic.get("download_url_list"))
                        for pic in images]
            # An image post can carry an audio-only play_addr. It is not an MP4 video.
            audio = urls(play_addr.get("uri"), (item.get("music") or {}).get("play_url"), play_addr)
            return gallery(**details, pictures=pictures, audio=audio)
        if item.get("aweme_type") in (68, 150) or "note_(id)/page" in loaders:
            raise MediaError("抖音图文未返回图片列表，请确认作品可见后重试。")
        return MediaSource(
            **details, coverUrl=(urls(video.get("cover")) or [None])[0],
            downloadUrl=self._build_no_watermark_url(play_addr, play_addr.get("uri", "")),
        )

    @staticmethod
    def _build_no_watermark_url(play_addr: dict, uri: str) -> str:
        urls = play_addr.get("url_list") or []
        if urls:
            return urls[0].replace("/playwm/", "/play/")
        if uri:
            return f"https://aweme.snssdk.com/aweme/v1/play/?line=0&ratio=720p&video_id={uri}"
        return ""


class DouyinDownloader:
    REFERER = "https://www.iesdouyin.com/"
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
    )

    @staticmethod
    def _cookie_input(cookie: str) -> str:
        # A Netscape cookie stream lets curl apply HTTPS and domain matching at
        # every redirect. Never put a session in argv or in a temporary file.
        domains = (".douyin.com", ".iesdouyin.com", ".douyinvod.com", "aweme.snssdk.com")
        if not cookie.isascii() or not cookie.isprintable():
            raise ValueError("抖音 Cookie 含有无效字符。")
        lines = ["# Netscape HTTP Cookie File"]
        for item in cookie.split(";"):
            name, sep, value = item.strip().partition("=")
            if not sep or not name or " " in name:
                continue
            for domain in domains:
                subdomains = "TRUE" if domain.startswith(".") else "FALSE"
                lines.append(f"{domain}\t{subdomains}\t/\tTRUE\t0\t{name}\t{value}")
        if len(lines) == 1:
            raise ValueError("请检查抖音 Cookie 格式。")
        return "\n".join(lines) + "\n"

    def download(self, url: str, output_path: str, progress_callback: callable | None = None, cookie: str = "") -> str:
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        command = [
            "curl",
            "-q",
            "--proto",
            "=http,https",
            "-L",
            "--fail",
            "--silent",
            "--show-error",
            "-A",
            self.USER_AGENT,
            "-e",
            self.REFERER,
            "-o",
            str(output),
        ]
        cookie_input = self._cookie_input(cookie) if cookie else None
        if cookie_input:
            command.extend(["--cookie", "-"])
        command.extend(["--", url])

        if progress_callback:
            progress_callback(20)
        completed = subprocess.run(command, input=cookie_input, capture_output=True, text=True)
        if completed.returncode != 0:
            raise ValueError(completed.stderr.strip() or "抖音视频下载失败。")
        if progress_callback:
            progress_callback(98)
        return str(output)
