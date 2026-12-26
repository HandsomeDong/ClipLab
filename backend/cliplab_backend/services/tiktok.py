from __future__ import annotations

import re

from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.media_web import MediaError, client_for, gallery, https_url, page_data, urls


class TikTokResolver:
    POST = re.compile(r"/(?:video|photo|v)/(\d+)(?:\.html)?(?:/|$)")

    def resolve_video(self, url: str, cookie: str = "") -> MediaSource:
        with client_for("tiktok", cookie) as client:
            response = client.get(https_url(url))
        if response.url.path.startswith("/login"):
            raise MediaError("TikTok 要求登录，请在设置中扫码或填写 Cookie。")
        response.raise_for_status()
        match = self.POST.search(response.url.path)
        if not match:
            raise MediaError("请使用 TikTok 单条作品的分享链接，并确认本机可以访问官网。")
        return self.parse_post(response.text, url, match[1])

    @staticmethod
    def parse_post(html: str, url: str, post_id: str) -> MediaSource:
        initial = page_data(html, "__UNIVERSAL_DATA_FOR_REHYDRATION__", script_id=True)
        scope = initial.get("__DEFAULT_SCOPE__") or {}
        detail = scope.get("webapp.video-detail") or scope.get("webapp.photo-detail") or {}
        if detail.get("statusCode") not in (None, 0, "0"):
            raise MediaError("TikTok 未开放该作品，请确认账号可以访问后重试。")
        post = (detail.get("itemInfo") or {}).get("itemStruct")
        if not post:
            state = page_data(html, "SIGI_STATE", script_id=True)
            post = (state.get("ItemModule") or {}).get(post_id)
        if not post or str(post.get("id") or post_id) != post_id:
            raise MediaError("TikTok 未返回作品，请在设置中登录并确认官网可以正常访问。")
        if (post.get("privateItem") or post.get("secret") or post.get("isPrivate")
                or post.get("downloadSetting") in (3, "3") or post.get("allowDownload") is False):
            raise MediaError("此 TikTok 作品不允许下载。")

        user = post.get("author") or {}
        video = post.get("video") or {}
        details = dict(platform="tiktok", shareUrl=url, resolvedId=post_id,
                       title=post.get("desc") or f"TikTok_{post_id}",
                       author=(user.get("nickname") or user.get("uniqueId") or "Unknown")
                       if isinstance(user, dict) else str(user), duration=video.get("duration") or 0)
        images = (post.get("imagePost") or {}).get("images")
        if images:
            pictures = [urls(image.get("imageURL"), image.get("displayImage")) for image in images]
            audio = urls((post.get("music") or {}).get("playUrl"))
            return gallery(**details, pictures=pictures, audio=audio)

        variants = sorted(video.get("bitrateInfo") or [], key=lambda entry: entry.get("Bitrate") or 0, reverse=True)
        sources = urls(video.get("downloadAddr"), video.get("playAddr"), [v.get("PlayAddr") for v in variants])
        if not sources:
            raise MediaError("TikTok 没有返回可用的视频地址。")
        return MediaSource(**details, coverUrl=(urls(video.get("cover")) or [None])[0],
                           downloadUrl=sources[0], videoBackups=sources[1:])
