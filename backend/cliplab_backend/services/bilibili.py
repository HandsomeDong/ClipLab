from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

import httpx

from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.media_web import MediaError, client_for, https_url, page_data, urls


def _part(url: str) -> int | None:
    value = parse_qs(urlsplit(url).query).get("p", [""])[0]
    if not value:
        return None
    if not re.fullmatch(r"[1-9]\d{0,4}", value):
        raise MediaError("B 站分 P 序号无效。")
    return int(value)


def _data(result: dict) -> dict:
    if result.get("code") not in (None, 0):
        raise MediaError("B 站未提供该作品，请检查登录状态、观看权限或稍后重试。")
    return result.get("data") or result.get("result") or {}


def _api(client: httpx.Client, endpoint: str, params: dict) -> dict:
    response = client.get("https://api.bilibili.com/x/" + endpoint, params=params)
    response.raise_for_status()
    return _data(response.json())


def _track(streams: list[dict], *, video: bool = False) -> list[str]:
    usable = []
    for stream in streams:
        if stream.get("drm_tech_type") or stream.get("drmTechType"):
            continue
        candidates = urls(stream.get("baseUrl"), stream.get("base_url"),
                          stream.get("backupUrl"), stream.get("backup_url"))
        if candidates:
            # Prefer H.264 at the highest available resolution for broad playback support.
            avc = stream.get("codecid") == 7 or str(stream.get("codecs")).startswith("avc")
            bitrate = stream.get("bandwidth") or 0
            score = (stream.get("height") or 0, avc, bitrate) if video else (bitrate,)
            usable.append((score, candidates))
    return max(usable, key=lambda item: item[0])[1] if usable else []


class BilibiliResolver:
    VIDEO = re.compile(r"^/video/(BV[a-zA-Z0-9]+|av\d+)(?:/|$)", re.I)

    def resolve_video(self, url: str, cookie: str = "") -> MediaSource:
        with client_for("bilibili", cookie) as client:
            response = client.get(https_url(url))
            response.raise_for_status()
            match = self.VIDEO.match(response.url.path)
            if not match:
                raise MediaError("请粘贴 B 站单条视频的 BV、av 链接或对应的短链接。")
            video_id = match[1]
            part = _part(url) or _part(str(response.url)) or 1
            client.headers["Referer"] = f"https://www.bilibili.com/video/{video_id}/"
            state = page_data(response.text, "__INITIAL_STATE__")
            info = state.get("videoData") or {}
            key = {"aid": video_id[2:]} if video_id.lower().startswith("av") else {"bvid": video_id}
            if not info:
                info = _api(client, "web-interface/view", key)
            pages = info.get("pages") or []
            if part > len(pages or [info]):
                raise MediaError("该视频没有指定的分 P，请检查链接中的 p 参数。")
            page = pages[part - 1] if pages else info
            cid = page.get("cid")
            if not cid or info.get("is_upower_exclusive") or (info.get("rights") or {}).get("pay"):
                raise MediaError("这条 B 站视频没有可直接下载的完整内容。")

            # A short link or a mobile page may contain a player for P1 even
            # when the user selected a different part. Do not mix the tracks.
            player = {}
            if int(state.get("p") or 1) == part:
                player = _data(page_data(response.text, "__playinfo__"))
            if not player or (player.get("cid") and str(player["cid"]) != str(cid)):
                player = _api(client, "player/playurl", {**key, "cid": cid, "qn": 80, "fnval": 16})
            return self.build_media(url, video_id, info, page, part, player)

    @staticmethod
    def build_media(url: str, video_id: str, info: dict, page: dict, part: int, player: dict) -> MediaSource:
        if (player.get("is_preview") or player.get("isPreview") or player.get("is_drm")
                or player.get("isDrm") or player.get("need_pay")):
            raise MediaError("该 B 站视频仅提供试看或受保护的内容。")
        title = info.get("title") or video_id
        if len(info.get("pages") or []) > 1:
            # Keep the part number even when the title is shortened for a file name.
            title = f"P{part:02d} {page.get('part') or title}"
        details = dict(
            platform="bilibili", shareUrl=url, resolvedId=video_id, title=title,
            author=(info.get("owner") or {}).get("name") or "Unknown",
            duration=page.get("duration") or info.get("duration") or 0, coverUrl=info.get("pic"),
        )
        dash = player.get("dash") or {}
        video = _track(dash.get("video") or [], video=True)
        audio = _track(dash.get("audio") or [])
        if video:
            if dash.get("audio") and not audio:
                raise MediaError("B 站音轨不可用，已停止下载。")
            return MediaSource(
                **details, downloadUrl=video[0], videoBackups=video[1:],
                audioUrl=audio[0] if audio else None, audioBackups=audio[1:],
            )

        segments = [urls(segment.get("url"), segment.get("backup_url")) for segment in player.get("durl") or []]
        if not segments or not all(segments):
            raise MediaError("B 站未返回完整视频，请确认在官网可以正常播放。")
        return MediaSource(
            **details, downloadUrl=segments[0][0], videoBackups=segments[0][1:],
            videoSegments=[entry[0] for entry in segments] if len(segments) > 1 else [],
        )
