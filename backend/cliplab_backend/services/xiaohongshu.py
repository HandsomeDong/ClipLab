from __future__ import annotations

import re

from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.media_web import MediaError, client_for, gallery, https_url, page_data, urls


class XiaohongshuResolver:
    NOTE = re.compile(r"/(?:explore|discovery/item|user/profile/[^/]+|search_result)/([a-zA-Z0-9_-]+)(?:/|$)")

    def resolve_video(self, url: str, cookie: str = "") -> MediaSource:
        # Keep the complete share query for this request only. In particular
        # the original link may include a token required by the note page.
        with client_for("xiaohongshu", cookie) as client:
            response = client.get(https_url(url))
        if response.url.path.startswith("/login") or response.status_code == 401:
            raise MediaError("小红书要求登录，请在设置中扫码或填写 Cookie，再粘贴完整分享链接。")
        response.raise_for_status()
        match = self.NOTE.search(response.url.path)
        if not match:
            raise MediaError("未打开小红书笔记，请确认作品可见并重新复制完整链接。")
        return self.parse_post(response.text, url, match[1])

    @staticmethod
    def parse_post(html: str, url: str, note_id: str) -> MediaSource:
        state = page_data(html, "__INITIAL_STATE__")
        if not state and "__INITIAL_STATE__" in html:
            raise MediaError("无法读取小红书笔记的页面数据，页面格式可能已变化。")
        module = state.get("note") or {}
        records = module.get("noteDetailMap") or {}
        entry = records.get(note_id) or {}
        # A store key may be composite. Only accept a matching post, never
        # a recommendation which happens to be last on the page.
        if not entry.get("note"):
            entry = next((row for row in records.values() if isinstance(row, dict)
                          and str((row.get("note") or {}).get("noteId")) == note_id), {})
        mobile = state.get("noteData") or {}
        data = mobile.get("data") or {}
        note = entry.get("note") or data.get("noteData") or mobile.get("note") or module.get("note") or {}
        if not note and (mobile.get("noteId") or data.get("noteId")):
            note = mobile if mobile.get("noteId") else data
        if not note or str(note.get("noteId") or note.get("id") or note_id) != note_id:
            if (state.get("user") or {}).get("loggedIn") is True:
                raise MediaError("小红书已登录，但官网未返回该笔记，请检查作品可见范围和链接是否完整。")
            raise MediaError("小红书未返回该笔记。请确认已登录、作品可见并使用完整分享链接。")
        if note.get("isPrivate") or note.get("forbidDownload") is True:
            raise MediaError("该小红书笔记不允许下载。")

        user = note.get("user") or {}
        details = dict(platform="xiaohongshu", shareUrl=url, resolvedId=note_id,
                       title=note.get("title") or note.get("desc") or f"小红书_{note_id}",
                       author=user.get("nickname") or user.get("nickName") or "Unknown")
        images = note.get("imageList") or note.get("images") or []
        video = note.get("video") or {}
        media = video.get("media") or {}
        streams = media.get("stream") or {}
        # Video notes usually have a one-item imageList containing the cover.
        if note.get("type") == "video" or (streams and not images):
            choices = []
            for codec in ("h264", "h265", "av1"):
                variants = streams.get(codec) or []
                for variant in sorted(variants, key=lambda s: (s.get("height") or 0, s.get("bitrate") or 0),
                                      reverse=True):
                    choices.extend(urls(variant))
            choices.extend(urls(video.get("playUrl"), video.get("url")))
            if not choices:
                raise MediaError("小红书视频没有可用的播放地址，请检查笔记权限和登录状态。")
            return MediaSource(
                **details, duration=video.get("duration") or (media.get("video") or {}).get("duration") or 0,
                coverUrl=(urls(images[0].get("urlDefault"), images[0]) or [None])[0] if images else None,
                downloadUrl=choices[0], videoBackups=choices[1:],
            )

        pictures = []
        for image in images:
            if isinstance(image, str):
                pictures.append(urls(image))
                continue
            infos = image.get("infoList") or []
            default = [info for info in infos if info.get("imageScene") in ("WB_DFT", "WF_DFT")]
            pictures.append(urls(image.get("urlDefault"), default, image, infos, image.get("urlPre")))
        audio = urls(note.get("audio"), note.get("audioUrl"), note.get("music"),
                     note.get("musicInfo"), note.get("bgm"), note.get("bgmUrl"))
        return gallery(**details, duration=0, pictures=pictures, audio=audio)
