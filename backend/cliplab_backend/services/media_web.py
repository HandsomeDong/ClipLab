"""Shared routing, scoped HTTP requests and structured page data for single posts."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from contextvars import ContextVar
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from cliplab_backend.schemas import MediaSource
from cliplab_backend.services.download_utils import extract_urls

# Server jobs supply a transport that enforces public IPs on every connection.
# Desktop clients retain their original network and system proxy behavior.
job_transport: ContextVar[Callable[[], httpx.BaseTransport] | None] = ContextVar("job_transport", default=None)

NAMES = {
    "douyin": "抖音", "kuaishou": "快手", "xiaohongshu": "小红书",
    "bilibili": "哔哩哔哩", "tiktok": "TikTok",
}
PAGE_DOMAINS = {
    "douyin": ("douyin.com", "iesdouyin.com"),
    "kuaishou": ("kuaishou.com", "chenzhongtech.com", "chenzhongtech.cn"),
    "xiaohongshu": ("xiaohongshu.com", "xhslink.com", "xhs.cn"),
    "bilibili": ("bilibili.com", "b23.tv", "bili2233.cn"),
    "tiktok": ("tiktok.com",),
}
MEDIA_DOMAINS = {
    "douyin": ("douyinpic.com", "douyinstatic.com", "douyinvod.com", "byteimg.com",
               "bytecdn.cn", "aweme.snssdk.com", "amemv.com", "douyincdn.com"),
    "kuaishou": ("yximgs.com", "kwimgs.com", "kwaicdn.com", "kwai.net", "gifshow.com"),
    "xiaohongshu": ("xhscdn.com", "xhsimg.com"),
    "bilibili": ("bilivideo.com", "bilivideo.cn", "hdslb.com", "biliapi.net"),
    "tiktok": ("tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "tiktokv.com",
               "tiktokv.us", "byteoversea.com", "ibytedtos.com", "tiktokcdn-in.com",
               "tiktokcdn-row.com", "tiktokcdn-asia.com", "ttwstatic.com"),
}
# CDN access is separate from credential scope. Shorteners are never given logins.
COOKIE_DOMAINS = {
    "douyin": ("douyin.com", "iesdouyin.com", "douyinvod.com", "aweme.snssdk.com"),
    "kuaishou": ("kuaishou.com", "kwaicdn.com"),
    "xiaohongshu": ("xiaohongshu.com",),
    "bilibili": ("bilibili.com",),
    "tiktok": ("tiktok.com",),
}
DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36")


class MediaError(ValueError):
    """A fixed, user-facing message. Never interpolate raw network exceptions."""


def in_domains(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def detect_platform(url: str) -> str:
    try:
        target = urlsplit(url)
        host = target.hostname or ""
        if (target.scheme not in ("http", "https") or target.username is not None
                or target.password is not None or not re.fullmatch(r"[a-z0-9.-]+", host)
                or target.port not in (None, 443 if target.scheme == "https" else 80)):
            return "unknown"
    except ValueError:
        return "unknown"
    return next((key for key, domains in PAGE_DOMAINS.items() if in_domains(host, domains)), "unknown")


def extract_share_url(text: str) -> str | None:
    urls = extract_urls(text)
    return next((url for url in urls if detect_platform(url) != "unknown"), urls[0] if urls else None)


def display_link(text: str) -> str:
    """A share query may contain access tokens, tracking IDs or an entire login redirect."""
    link = extract_share_url(text) or ""
    platform = detect_platform(link)
    if platform == "unknown":
        return "未识别的分享链接"
    url = urlsplit(link)
    part = parse_qs(url.query).get("p", [""])[0]
    query = "p=" + part if platform == "bilibili" and re.fullmatch(r"[1-9]\d{0,4}", part) else ""
    return urlunsplit((url.scheme, url.hostname, url.path, query, ""))


def https_url(url: str) -> str:
    if url.startswith("//"):
        return "https:" + url
    if url.lower().startswith("http://"):
        return "https://" + url[7:]
    return url


def safe_host(url: httpx.URL, domains: tuple[str, ...]) -> bool:
    return (url.scheme == "https" and not url.userinfo and url.port is None
            and in_domains(url.host, domains))


def client_for(platform: str, cookie: str, *, media: bool = False) -> httpx.Client:
    if cookie and (not cookie.isascii() or not cookie.isprintable()):
        raise MediaError("手填 Cookie 含有无效字符，请在设置里检查。")
    domains = PAGE_DOMAINS[platform] + (MEDIA_DOMAINS[platform] if media else ())

    def restrict(request: httpx.Request) -> None:
        # Re-check the destination on each redirect, before any bytes are sent.
        if not safe_host(request.url, domains):
            raise MediaError("平台返回了不受支持的跳转地址，已停止请求。")
        request.headers.pop("cookie", None)
        # A shared web account is scoped to the site where the user signed in.
        # Never copy it to shorteners, redirects to other sites or media CDNs.
        host = request.url.host
        if transport:
            home = PAGE_DOMAINS[platform][0]
            permitted = host in (home, "www." + home) or (platform == "bilibili" and host == "api.bilibili.com")
        else:
            permitted = in_domains(host, COOKIE_DOMAINS[platform])
        if cookie and permitted:
            request.headers["Cookie"] = cookie

    transport = job_transport.get()
    return httpx.Client(
        **({"transport": transport(), "trust_env": False} if transport else {}),
        headers={"User-Agent": DESKTOP_UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
                 "Referer": "https://www." + PAGE_DOMAINS[platform][0] + "/"},
        timeout=60 if media else 25, follow_redirects=True, max_redirects=8,
        event_hooks={"request": [restrict]},
    )


# Only these value tokens are accepted in addition to JSON. Always consume
# quoted strings verbatim, including escaped quotes and literal words in captions.
_JS_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\bundefined\b|\bnew\s+(?:Map|Set)\s*\(\s*\[\s*\]\s*\)')


def _json_token(match: re.Match) -> str:
    value = match[0]
    if value.startswith('"'):
        return value
    if value == "undefined":
        return "null"
    return "{}" if "Map" in value else "[]"


def page_data(html: str, name: str, *, script_id: bool = False) -> dict:
    """Read embedded JSON without executing JavaScript or editing quoted strings."""
    tag = re.escape(name)
    pattern = (rf"""<script\b[^>]*\bid=["']{tag}["'][^>]*>\s*""" if script_id
               else rf"(?<![\w$])(?:window\.)?{tag}\s*=\s*")
    for match in re.finditer(pattern, html):
        try:
            obj, _ = json.JSONDecoder().raw_decode(html, match.end())
        except ValueError:
            end = html.find("</script>", match.end())
            src = html[match.end():end if end != -1 else None]
            cleaned = _JS_TOKEN.sub(_json_token, src)
            try:
                obj, _ = json.JSONDecoder().raw_decode(cleaned)
            except ValueError:
                continue
        if isinstance(obj, dict):
            return obj
    return {}


def urls(*values) -> list[str]:
    """Flatten the URL containers used by the sites, keeping their original preference order."""
    result = []
    for value in values:
        if isinstance(value, dict):
            result.extend(urls(*(value.get(key) for key in (
                "url", "urlList", "url_list", "UrlList", "src", "masterUrl", "backupUrls",
                "playUrl", "play_url", "audioUrl",
            ) if key in value)))
        elif isinstance(value, (tuple, list)):
            result.extend(urls(*value))
        elif isinstance(value, str) and value.startswith(("http://", "https://", "//")):
            result.append(https_url(value))
    return list(dict.fromkeys(result))


def gallery(*, pictures: list[list[str]], audio: list[str], **details) -> MediaSource:
    if not pictures or not all(pictures):
        raise MediaError("图文中有图片地址缺失，请确认作品可见后重试。")
    return MediaSource(
        **details, mediaType="gallery", coverUrl=pictures[0][0],
        imageUrls=[choices[0] for choices in pictures],
        imageBackups=[choices[1:] for choices in pictures],
        audioUrl=audio[0] if audio else None, audioBackups=audio[1:],
    )
