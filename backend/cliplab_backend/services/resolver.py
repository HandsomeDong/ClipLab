from __future__ import annotations

from collections.abc import Callable

from cliplab_backend.schemas import MediaSource, PlatformCookies
from cliplab_backend.services.bilibili import BilibiliResolver
from cliplab_backend.services.douyin import DouyinDownloader, DouyinResolver, DouyinVisibilityError
from cliplab_backend.services.download_utils import build_output_path
from cliplab_backend.services.kuaishou import KuaishouDownloader, KuaishouResolver
from cliplab_backend.services.media_download import DownloadResult, download_media
from cliplab_backend.services.media_web import (
    NAMES, MediaError, detect_platform, display_link, extract_share_url, https_url, job_transport,
)
from cliplab_backend.services.tiktok import TikTokResolver
from cliplab_backend.services.xiaohongshu import XiaohongshuResolver


class ResolverService:
    def __init__(self) -> None:
        self.douyin = DouyinResolver()
        self.douyin_downloader = DouyinDownloader()
        self.kuaishou = KuaishouResolver()
        self.kuaishou_downloader = KuaishouDownloader()
        self.resolvers = {
            "douyin": self.douyin, "kuaishou": self.kuaishou, "xiaohongshu": XiaohongshuResolver(),
            "bilibili": BilibiliResolver(), "tiktok": TikTokResolver(),
        }

    def close(self) -> None:
        self.douyin.close()
        self.kuaishou.close()
        self.kuaishou_downloader.close()

    def can_handle(self, text: str) -> bool:
        return detect_platform(extract_share_url(text) or "") in self.resolvers

    def resolve(self, text: str, douyin_cookie: str = "", kuaishou_cookie: str = "",
                *, cookies: PlatformCookies | None = None) -> MediaSource:
        extracted = extract_share_url(text)
        if not extracted:
            raise MediaError("未找到有效的作品链接。")
        platform = detect_platform(extracted)
        if platform not in self.resolvers:
            raise MediaError("请使用抖音、快手、小红书、B 站或 TikTok 的单条作品链接。")
        credentials = cookies or PlatformCookies(douyinCookie=douyin_cookie, kuaishouCookie=kuaishou_cookie)
        try:
            media = self.resolvers[platform].resolve_video(https_url(extracted), credentials.cookie_for(platform))
        except (DouyinVisibilityError, MediaError):
            raise
        except Exception:
            # Transport and parsing errors may contain a signed URL or a raw login header.
            raise MediaError(f"{NAMES[platform]}解析失败，请检查网络、完整分享链接和登录状态。") from None
        if not media or media.platform != platform or not (media.downloadUrl or media.imageUrls):
            raise MediaError(f"{NAMES[platform]}未返回可用的作品，请检查链接、可见范围和登录状态。")
        media.shareUrl = display_link(text)
        return media

    def download_result(
        self, media: MediaSource, output_dir: str, progress_callback: Callable[[int], None],
        cookies: PlatformCookies,
    ) -> DownloadResult:
        if media.platform not in self.resolvers:
            raise MediaError("暂不支持此平台。")
        cookie = cookies.cookie_for(media.platform)
        try:
            if job_transport.get() and media.downloadUrl:
                media.downloadUrl = https_url(media.downloadUrl)
            if job_transport.get() or media.mediaType == "gallery" or media.platform not in ("douyin", "kuaishou"):
                return download_media(media, output_dir, progress_callback, cookie)
            if not media.downloadUrl:
                raise MediaError("无法获取视频下载链接。")
            output_path = build_output_path(output_dir, media.title, f"{media.platform}_{media.resolvedId}")
            downloader = self.douyin_downloader if media.platform == "douyin" else self.kuaishou_downloader
            result = downloader.download(media.downloadUrl, str(output_path), progress_callback, cookie)
            progress_callback(100)
            return DownloadResult(result)
        except MediaError:
            raise
        except OSError as error:
            raise MediaError("文件读写失败，请检查保存路径、写入权限和磁盘空间。") from error
        except Exception:
            raise MediaError(f"{NAMES[media.platform]}下载失败，请检查网络与登录状态或稍后重试。") from None

    def download(
        self, media: MediaSource, output_dir: str, progress_callback: Callable[[int], None],
        douyin_cookie: str = "", kuaishou_cookie: str = "", *, cookies: PlatformCookies | None = None,
    ) -> str:
        credentials = cookies or PlatformCookies(douyinCookie=douyin_cookie, kuaishouCookie=kuaishou_cookie)
        return self.download_result(media, output_dir, progress_callback, credentials).path
