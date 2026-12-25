from __future__ import annotations

from typing import Callable
from urllib.parse import urlsplit

from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.douyin import DouyinDownloader, DouyinResolver, DouyinVisibilityError
from cliplab_backend.services.download_utils import build_output_path, extract_urls
from cliplab_backend.services.kuaishou import KuaishouDownloader, KuaishouResolver


def detect_platform(url: str) -> str:
    try:
        target = urlsplit(url)
        host = target.hostname or ""
        if (target.scheme not in ("http", "https") or target.username is not None or target.password is not None
                or target.port not in (None, 443 if target.scheme == "https" else 80)):
            return "unknown"
    except ValueError:
        return "unknown"
    if any(host == domain or host.endswith("." + domain) for domain in ("douyin.com", "iesdouyin.com")):
        return "douyin"
    if any(host == domain or host.endswith("." + domain) for domain in ("kuaishou.com", "chenzhongtech.com", "chenzhongtech.cn")):
        return "kuaishou"
    return "unknown"


def extract_share_url(text: str) -> str | None:
    urls = extract_urls(text)
    for url in urls:
        if detect_platform(url) != "unknown":
            return url
    return urls[0] if urls else None


class ResolverService:
    def __init__(self) -> None:
        self.douyin = DouyinResolver()
        self.douyin_downloader = DouyinDownloader()
        self.kuaishou = KuaishouResolver()
        self.kuaishou_downloader = KuaishouDownloader()

    def close(self) -> None:
        self.douyin.close()
        self.kuaishou.close()
        self.kuaishou_downloader.close()

    def can_handle(self, text: str) -> bool:
        extracted = extract_share_url(text)
        return bool(extracted and detect_platform(extracted) != "unknown")

    def resolve(self, text: str, douyin_cookie: str = "", kuaishou_cookie: str = "") -> MediaSource:
        extracted = extract_share_url(text)
        if not extracted:
            raise ValueError("未找到有效的视频链接。")

        platform = detect_platform(extracted)
        if platform == "unknown":
            raise ValueError("当前仅支持抖音和快手单视频分享链接。")

        resolver, cookie = (self.douyin, douyin_cookie) if platform == "douyin" else (self.kuaishou, kuaishou_cookie)
        try:
            media = resolver.resolve_video(extracted, cookie)
        except DouyinVisibilityError:
            raise
        except Exception:
            if cookie:
                # Transport errors can contain request headers. Never persist those in task logs.
                raise ValueError(f"{platform} 视频解析失败，请检查链接和登录状态后重试。") from None
            raise

        if not media or not media.downloadUrl:
            raise ValueError(f"{platform} 视频解析失败，请检查链接或稍后重试。")
        return media

    def download(
        self,
        media: MediaSource,
        output_dir: str,
        progress_callback: Callable[[int], None],
        douyin_cookie: str = "",
        kuaishou_cookie: str = "",
    ) -> str:
        if not media.downloadUrl:
            raise ValueError("无法获取视频下载链接。")

        output_path = build_output_path(output_dir, media.title, f"{media.platform}_{media.resolvedId}")
        if media.platform == "douyin":
            downloader, cookie = self.douyin_downloader, douyin_cookie
        elif media.platform == "kuaishou":
            downloader, cookie = self.kuaishou_downloader, kuaishou_cookie
        else:
            raise ValueError(f"平台 {media.platform} 暂未支持下载。")

        try:
            result = downloader.download(media.downloadUrl, str(output_path), progress_callback, cookie)
        except OSError:
            raise
        except Exception:
            if cookie:
                raise ValueError(f"{media.platform} 视频下载失败，请检查登录状态或稍后重试。") from None
            raise

        progress_callback(100)
        return result
