"""Fixed first-party login checks. No platform payloads or identifiers reach the UI."""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import unquote

import httpx
from fastapi import HTTPException

from ..services.media_web import DESKTOP_UA, NAMES, PAGE_DOMAINS, page_data
from . import network

SESSION_NAMES = {
    "douyin": {"sessionid", "sessionid_ss", "sid_tt"},
    "kuaishou": {"kuaishou.server.web_st", "kuaishou.server.web_ph",
                 "kuaishou.server.webday7_st", "kuaishou.server.webday7_ph"},
    "xiaohongshu": {"web_session"},
    "bilibili": {"SESSDATA"},
    "tiktok": {"sessionid", "sessionid_ss", "sid_tt"},
}
STATUS_URL = {
    "bilibili": "https://api.bilibili.com/x/web-interface/nav",
    "xiaohongshu": "https://www.xiaohongshu.com/explore",
    "douyin": "https://www.douyin.com/user/self",
    "kuaishou": "https://www.kuaishou.com/brilliant",
    "tiktok": "https://www.tiktok.com/",
}


def has_session(platform: str, items) -> bool:
    return any(name in SESSION_NAMES[platform] and value and value.lower() not in
               ("0", "null", "undefined", "deleted", "false") for name, value in items)


def valid_header(value: str) -> bool:
    return bool(value and len(value) <= 32768 and value.isascii() and value.isprintable()
                and all(re.match(r"^[\w!#$%&'*+.^|`~-]+=", pair.strip())
                        for pair in value.rstrip("; ").split(";")))


def client_for_status(platform: str) -> httpx.Client:
    return httpx.Client(transport=network.PublicTransport(lambda: None), trust_env=False,
                        follow_redirects=False, timeout=6, headers={
                            "User-Agent": DESKTOP_UA, "Cache-Control": "no-cache",
                            "Referer": "https://www." + PAGE_DOMAINS[platform][0] + "/"})


def first_party_state(platform: str, html: str) -> bool | None:
    if platform == "bilibili":
        result = json.loads(html)
        if result.get("code") == -101:
            return False
        flag = (result.get("data") or {}).get("isLogin")
        return flag if result.get("code") == 0 and isinstance(flag, bool) else None
    if platform == "xiaohongshu":
        user = page_data(html, "__INITIAL_STATE__").get("user") or {}
        guest = (user.get("userInfo") or {}).get("guest")
        if guest is True or user.get("loggedIn") is False:
            return False
        if user.get("loggedIn") is True or guest is False:
            return True
    if platform == "tiktok":
        state = page_data(html, "__UNIVERSAL_DATA_FOR_REHYDRATION__", script_id=True)
        context = state.get("__DEFAULT_SCOPE__", {}).get("webapp.app-context", {})
        if isinstance(context.get("isLogin"), bool):
            return context["isLogin"]
        if (context.get("user") or {}).get("uid"):
            return True
    if platform == "douyin":
        state = page_data(unquote(html), "RENDER_DATA", script_id=True)
        for part in [state, *state.values()]:
            if isinstance(part, dict):
                for info in (part, part.get("user"), part.get("userInfo")):
                    if isinstance(info, dict) and isinstance(info.get("isLogin"), bool):
                        return info["isLogin"]
    if platform == "kuaishou":
        state = page_data(html, "__APOLLO_STATE__")
        for data in [state, *state.values()]:
            if isinstance(data, dict):
                user = (data.get("ROOT_QUERY") or {}).get("visionProfile")
                if isinstance(user, dict) and (user.get("userProfile") or {}).get("userId"):
                    return True
    return None


def check_cookie(platform: str, value: str) -> str:
    if not valid_header(value) or not has_session(platform, (
            pair.strip().split("=", 1) for pair in value.rstrip("; ").split(";"))):
        return "guest"
    try:
        with client_for_status(platform) as client:
            with client.stream("GET", STATUS_URL[platform], headers={"Cookie": value}) as response:
                if response.status_code == 401:
                    return "guest"
                if response.status_code in (403, 429):
                    return "restricted"
                if response.status_code != 200:
                    return "unknown"
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 5_000_000:
                        return "unknown"
                text = data.decode("utf-8", "replace")
                if platform == "xiaohongshu" and "300012" in text and "当前网络存在风险" in text:
                    return "restricted"
                flag = first_party_state(platform, text)
                if flag is not None:
                    return "verified" if flag else "guest"
                if platform != "bilibili" and "<script" in text.lower():
                    return "dynamic"
    except Exception:
        pass
    return "unknown"


async def require_account(platform: str, value: str, browser=None):
    status = await asyncio.to_thread(check_cookie, platform, value)
    if status == "dynamic" and browser and browser.enabled:
        # Only a JS app shell needs rendering. Do not retry guest / blocked responses.
        status = await browser.verify(platform, value)
    if status != "verified":
        reason = {"restricted": "限制了本次访问", "guest": "未检测到有效登录"}.get(
            status, "暂时无法确认登录，请检查网络或使用官网验证")
        raise HTTPException(409, f"{NAMES[platform]}{reason}，原有账号未更改。")
