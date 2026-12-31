"""On-demand NAS browser worker. It listens exclusively on loopback.

A visible window always has a fresh profile. Saved profiles can only resolve a
supported work through the existing resolver. No profile reader, login data
export, URL bar, password entry, file access or remote debugging port is exposed.
"""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import os
import re
import secrets
import shutil
import socket
import tempfile
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from ..services.media_web import (
    MEDIA_DOMAINS, PAGE_DOMAINS, MediaError, detect_platform,
    extract_share_url, job_transport, safe_host,
)
from ..services.resolver import ResolverService
from .browser_client import WindowAction
from .accounts import STATUS_URL, valid_header
from .network import PublicTransport
from .official_login import signed_in, stage

OFFICIAL = {
    "douyin": "https://www.douyin.com/",
    "kuaishou": "https://www.kuaishou.com/brilliant",
    "xiaohongshu": "https://www.xiaohongshu.com/login",
    "bilibili": "https://passport.bilibili.com/login?gourl=https%3A%2F%2Fwww.bilibili.com%2F",
    "tiktok": "https://www.tiktok.com/login/qrcode",
}
ASSETS = {
    "douyin": ("douyinliving.com", "bytedance.com", "bytedance.net", "bytednsdoc.com",
               "bytegoofy.com", "byteeffecttos.com", "bytetos.com", "bytescm.com",
               "bytegecko.com", "snssdk.com", "zijieapi.com", "toutiao.com", "volces.com"),
    "kuaishou": ("ksapisrv.com", "kwai.com", "kspkg.com", "kstv.com", "ks-cdn.com"),
    "xiaohongshu": ("xhs.cn", "xiaohongshu.net"),
    "bilibili": ("geetest.com", "geevisit.com", "biligame.com"),
    "tiktok": ("tiktokcdn.com", "tiktokcdn-eu.com", "tiktokcdn-us.com",
               "tiktokv.com", "tiktokw.us", "byteoversea.com", "ibytedtos.com"),
}
WIDTH, HEIGHT = 1216, 760
TTL, IDLE = 300, 65
DOUYIN_STATIC = {"lf-rc1.yhgfb-cn-static.com", "lf-rc2.yhgfb-cn-static.com"}
BILI_STATUS = "https://api.bilibili.com/x/web-interface/nav"
POINTER_ACTIONS = {"down", "move", "up", "release"}

# Only a known work page may use a saved browser. Share shorteners and other
# hosts can redirect to it but never need access to the browser.
WORK_PATHS = {
    "douyin": r"/(?:share/)?(?:video|note|slides)/\d+/?",
    "kuaishou": r"/(?:short-video|photo|fw/photo|profile)/[\w-]+/?",
    "xiaohongshu": r"/(?:explore|discovery/item|user/profile/[\w-]+|search_result)/[\w-]+/?",
    "bilibili": r"/video/(?:[bB][vV][a-zA-Z0-9]+|[aA][vV]\d+)/?",
    "tiktok": r"/(?:@[\w.-]+/)?(?:video|photo|v)/\d+(?:\.html)?/?",
}


def work_page(platform: str, url: httpx.URL) -> bool:
    domain = PAGE_DOMAINS[platform][0]
    if not safe_host(url, (domain,)):
        return False
    if platform == "bilibili" and url.host == "api.bilibili.com":
        return url.path in ("/x/web-interface/view", "/x/player/playurl")
    return (url.host in (domain, "www." + domain, "m." + domain)
            and bool(re.fullmatch(WORK_PATHS[platform], url.path)))


def allowed_url(platform: str, url: str, *, top: bool) -> bool:
    if platform not in OFFICIAL:
        return False
    domains = PAGE_DOMAINS[platform][:1]
    if not top:
        domains += MEDIA_DOMAINS[platform] + ASSETS[platform]
    try:
        target = httpx.URL(url)
        if platform == "douyin" and not top and target.host in DOUYIN_STATIC:
            return safe_host(target, (target.host,))
        return safe_host(target, domains)
    except (ValueError, httpx.InvalidURL):
        return False


def public_host(name: str) -> bool:
    try:
        answers = socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(a[4][0]) for a in answers]
        return bool(ips) and all(x.is_global and not x.is_multicast and not x.is_reserved for x in ips)
    except (ValueError, OSError):
        return False


async def bilibili_logged_in(context) -> bool | None:
    """Return only the first-party login flag. Unavailable is different from signed out."""
    try:
        async with asyncio.timeout(5):
            if not await asyncio.to_thread(public_host, "api.bilibili.com"):
                return None
            response = await context.request.get(
                BILI_STATUS, timeout=4000, max_redirects=0,
                headers={"Referer": "https://www.bilibili.com/", "Cache-Control": "no-cache"},
            )
            try:
                if response.status != 200:
                    return None
                result = await response.json()
                data = result.get("data")
                if result.get("code") == 0 and isinstance(data, dict) and data.get("isLogin") is True:
                    return True
                if result.get("code") == -101:
                    return False
            finally:
                await response.dispose()
    except Exception:
        # Never log the provider response or the URL of a login redirect.
        return None
    return None


class BrowserPages(httpx.BaseTransport):
    """Use the browser's own request client only on its first-party page hosts.

    The resolver follows redirects itself. Media downloads remain on the
    streaming, DNS-pinned transport in the web worker.
    """

    def __init__(self, platform, context, loop):
        self.platform, self.context, self.loop = platform, context, loop
        self.anonymous = PublicTransport(lambda: None)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if request.method != "GET" or not safe_host(url, PAGE_DOMAINS[self.platform]):
            raise MediaError("仅允许读取本平台的作品。")
        # The mobile Douyin resolver normally starts on iesdouyin.com. Visit
        # the corresponding first-party share page first when a profile exists.
        # Redirects to a separate host still use the anonymous transport.
        if (self.platform == "douyin" and url.host == "www.iesdouyin.com"
                and re.fullmatch(r"/share/(?:video|note)/\d+/", url.path)):
            candidate = url.copy_with(host="www.douyin.com")
            if public_host(candidate.host):
                alternate = httpx.Request("GET", candidate, headers={"user-agent": request.headers["user-agent"]})
                with suppress(MediaError):
                    response = self.fetch(alternate)
                    if response.status_code == 200 and b"_ROUTER_DATA" in response.content:
                        return response
        if not work_page(self.platform, url):
            return self.anonymous.handle_request(request)
        if not public_host(url.host):
            raise MediaError("平台官网地址不可用。")
        return self.fetch(request)

    def fetch(self, request: httpx.Request) -> httpx.Response:
        pending = asyncio.run_coroutine_threadsafe(self.read(request), self.loop)
        try:
            return pending.result(timeout=26)
        except Exception:
            pending.cancel()
            raise MediaError("平台官网请求失败。") from None

    async def read(self, request):
        headers = {k: v for k, v in request.headers.items()
                   if k in ("accept", "accept-language", "referer", "user-agent")}
        response = await self.context.request.get(str(request.url), headers=headers,
                                                  timeout=22000, max_redirects=0)
        try:
            keep = {k: v for k, v in response.headers.items() if k in ("content-type", "location")}
            return httpx.Response(response.status, headers=keep, content=await response.body())
        finally:
            await response.dispose()

    def close(self):
        self.anonymous.close()


class Window:
    def __init__(self, platform, owner, directory):
        self.platform, self.owner, self.directory = platform, owner, directory
        self.context = self.page = None
        self.parents = []
        self.deadline = time.monotonic() + TTL
        self.last = time.monotonic()
        self.seen = False
        self.pressed = False
        self.verified = False
        self.next_check = 0.0
        self.check_failed = False
        self.checking = False
        self.compact = self.expanded = False
        self.reset_flow()

    def reset_flow(self):
        self.opened = time.monotonic()
        self.tried_login = self.saw_scan = self.saw_verification = False
        self.expanded = self.verified = False

    def expired(self):
        return time.monotonic() >= min(self.deadline, self.last + (180 if self.compact else IDLE))

    def private_to(self, platform, owner):
        return self.platform == platform and secrets.compare_digest(self.owner, owner)

    def can_display(self):
        return (self.page is not None and not self.page.is_closed()
                and allowed_url(self.platform, self.page.url, top=True))

    async def return_to_parent(self):
        self.pressed = False
        while self.parents:
            self.page = self.parents.pop()
            if self.can_display():
                await self.page.bring_to_front()
                return

    async def restricted(self):
        # A risk notice is not a successful sign-in even if its URL changed.
        if self.platform != "xiaohongshu":
            return False
        return (await self.page.get_by_text("300012", exact=True).first.is_visible()
                or await self.page.get_by_text("当前网络存在风险").first.is_visible())

    def status(self, state):
        self.last = time.monotonic()
        return {"state": state, "remaining": max(0, int(self.deadline - self.last))}

    async def check_bilibili(self, *, force=False):
        # A successful scan can close the tab, stay on /login, or navigate via
        # an intermediate page. Never send a frame from a non-official page.
        changed = (not self.can_display()
                   or httpx.URL(self.page.url).host != "passport.bilibili.com")
        if force or (not self.verified and ((changed and not self.checking)
                                            or time.monotonic() >= self.next_check)):
            result = await bilibili_logged_in(self.context)
            self.verified = result is True
            self.check_failed = result is None
            self.next_check = time.monotonic() + (3 if changed else 6)
        self.checking = changed
        if self.verified:
            return self.status("verified")
        if changed:
            return self.status("unavailable" if self.check_failed else "checking")
        return None

    async def release(self):
        if self.pressed:
            self.pressed = False
            if self.can_display():
                await self.page.mouse.up()

    async def pointer(self, cmd):
        if cmd.action == "release":
            await self.release()
        else:
            if None in (cmd.x, cmd.y):
                raise HTTPException(400, "请在登录页内操作。")
            if cmd.action == "down":
                await self.release()
            elif not self.pressed:
                raise HTTPException(409, "拖动已结束，请重新按住。")
            try:
                await self.page.mouse.move(cmd.x * WIDTH, cmd.y * HEIGHT)
                if cmd.action == "down":
                    await self.page.mouse.down()
                    self.pressed = True
            finally:
                if cmd.action == "up":
                    await self.release()
        self.last = time.monotonic()
        return {"ok": True}

    async def press_key(self, key):
        # No input values are queried. Only an explicitly focused, visible
        # phone/numeric control on the platform itself may receive a key.
        if self.platform != "douyin" or not key or self.pressed:
            raise HTTPException(400, "请先在抖音官网选择数字输入框。")
        selector = (
            'input:focus:visible:enabled:not([readonly]):not([type=password])'
            ':is([type=tel],[type=number],[inputmode=tel],[inputmode=numeric],'
            '[autocomplete=tel],[autocomplete=one-time-code],'
            '[placeholder*="手机"],[placeholder*="验证码"],[placeholder*="短信"],'
            '[aria-label*="手机"],[aria-label*="验证码"])'
        )
        page = self.page
        for frame in page.frames:
            if not allowed_url(self.platform, frame.url, top=True):
                continue
            try:
                field = await frame.query_selector(selector)
                if (field is None or not await field.evaluate(
                        "el => document.hasFocus() && document.activeElement === el")):
                    continue
                if page is not self.page or not self.can_display():
                    break
                await field.press(key, timeout=1200)
                self.last = time.monotonic()
                return {"ok": True}
            except Exception:
                # A navigation or detached control must not replay the key.
                break
        raise HTTPException(409, "先点击抖音官网里的手机号或短信验证码输入框，再使用数字键盘。")


class Portal:
    def __init__(self, root: Path):
        self.root = root
        self.current: Window | None = None
        self.lock = asyncio.Lock()
        self.resolve_lock = asyncio.Lock()
        self.engine = None

    def prepare(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.root):
            pass
        for path in self.root.glob(".pending-*"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
        for platform in OFFICIAL:
            path = self.root / platform
            old = self.root / (".old-" + platform)
            if old.exists() and not path.exists():
                old.rename(path)
            elif old.exists():
                shutil.rmtree(old)

    async def launch(self, profile: Path, *, proxy=None):
        if self.engine is None:
            from playwright.async_api import async_playwright
            self.engine = await async_playwright().start()
        return await self.engine.chromium.launch_persistent_context(
            str(profile), headless=True, viewport={"width": WIDTH, "height": HEIGHT},
            channel="chromium", executable_path=os.getenv("CLIPLAB_CHROMIUM") or None, proxy=proxy,
            locale="zh-CN", timezone_id="Asia/Shanghai", accept_downloads=False,
            service_workers="block", permissions=[], timeout=18000,
            args=["--disable-background-networking", "--disable-notifications",
                  "--disable-gpu", "--disable-extensions", "--disk-cache-size=10485760",
                  "--disable-dev-shm-usage", "--disable-sync", "--mute-audio",
                  "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
        )

    async def open_page(self, win, *, verify_header=""):
        context = win.context = await self.launch(win.directory)
        self.bind_page(win, context.pages[0] if context.pages else await context.new_page())
        # Keep Chromium alive if the passport page closes itself after consent.
        if win.platform == "bilibili":
            await context.new_page()
            await win.page.bring_to_front()

        checked = set()

        async def guard(route):
            request = route.request
            try:
                top = request.is_navigation_request()
                if top:
                    # A popup's first navigation may precede creation of its Frame.
                    with suppress(Exception):
                        top = request.frame.parent_frame is None
                if request.resource_type == "eventsource":
                    if win.platform != "douyin":
                        return await route.abort()
                    top = True
                if request.resource_type == "media" or not allowed_url(win.platform, request.url, top=top):
                    return await route.abort()
                host = httpx.URL(request.url).host
                if host not in checked:
                    if not await asyncio.to_thread(public_host, host):
                        return await route.abort()
                    checked.add(host)
                await route.continue_()
            except Exception:
                with suppress(Exception):
                    await route.abort()

        await context.route("**/*", guard)

        async def guard_socket(ws):
            if win.platform == "douyin" and ws.url.startswith("wss://"):
                https = "https://" + ws.url[6:]
                if (allowed_url(win.platform, https, top=True)
                        and await asyncio.to_thread(public_host, httpx.URL(https).host)):
                    ws.connect_to_server()
                    return
            await ws.close()

        await context.route_web_socket("**/*", guard_socket)
        if verify_header:
            target = STATUS_URL[win.platform]
            # Only the exact first-party hostname. This verification context is
            # never assigned to self.current and has no view or input endpoint.
            scoped = []
            for pair in verify_header.rstrip("; ").split(";"):
                name, value = pair.strip().split("=", 1)
                scoped.append({"name": name, "value": value, "url": str(httpx.URL(target).copy_with(path="/")),
                               "secure": True})
            await context.add_cookies(scoped)
            await win.page.goto(target, wait_until="commit", timeout=8500)
        else:
            await self.load_login(win)

    async def verify(self, platform, value):
        if platform not in OFFICIAL or platform == "bilibili" or not valid_header(value):
            return "unknown"
        if self.resolve_lock.locked() or self.current:
            return "unknown"
        async with self.resolve_lock:
            pending = Path(tempfile.mkdtemp(prefix=".pending-", dir=self.root))
            win = Window(platform, secrets.token_hex(24), pending)
            try:
                async with asyncio.timeout(18):
                    await self.open_page(win, verify_header=value)
                    for _ in range(12):
                        await asyncio.sleep(.55)
                        if not win.can_display() or await win.restricted():
                            return "restricted"
                        if await signed_in(win, public_host=public_host):
                            return "verified"
            except Exception:
                return "unknown"
            finally:
                if win.context:
                    with suppress(Exception):
                        await win.context.close()
                shutil.rmtree(pending, ignore_errors=True)
            return "unknown"

    def bind_page(self, win, page):
        async def popup(other):
            if win.platform == "douyin":
                try:
                    if other.url in ("", "about:blank"):
                        await other.wait_for_url(lambda url: url not in ("", "about:blank"),
                                                 wait_until="commit", timeout=10000)
                    async with self.lock:
                        if (self.current is win and win.page is page and not other.is_closed()
                                and len(win.parents) < 3 and allowed_url(win.platform, other.url, top=True)):
                            await other.bring_to_front()
                            win.pressed = False
                            win.saw_verification = True
                            win.parents.append(page)
                            self.bind_page(win, other)
                            return
                except Exception:
                    pass
            with suppress(Exception):
                await other.close()

        win.page = page
        page.on("popup", popup)

    async def load_login(self, win):
        await win.release()
        win.reset_flow()
        if win.page.is_closed():
            self.bind_page(win, await win.context.new_page())
        win.seen = False
        win.checking = False
        win.next_check = time.monotonic() + 5
        await win.page.goto(OFFICIAL[win.platform], wait_until="commit", timeout=16000)

    async def close_window(self, *, save=False):
        win, self.current = self.current, None
        if win is None:
            return
        try:
            if win.context:
                await win.context.close()
            if save:
                dest = self.root / win.platform
                old = self.root / (".old-" + win.platform)
                if dest.exists():
                    dest.rename(old)
                try:
                    win.directory.rename(dest)
                except OSError:
                    if old.exists():
                        old.rename(dest)
                    raise
                if old.exists():
                    shutil.rmtree(old)
        finally:
            if win.directory.exists():
                shutil.rmtree(win.directory, ignore_errors=True)

    async def expire(self):
        while True:
            await asyncio.sleep(5)
            async with self.lock:
                if self.current and self.current.expired():
                    with suppress(Exception):
                        await self.close_window()

    async def command(self, platform, cmd):
        if platform not in OFFICIAL:
            raise HTTPException(404)
        async with self.lock:
            if self.current and self.current.expired():
                await self.close_window()
            win = self.current
            if cmd.action == "remove":
                if win or self.resolve_lock.locked():
                    raise HTTPException(409, "浏览器正在使用中，请稍后重试。")
                profile = self.root / platform
                if profile.exists():
                    shutil.rmtree(profile)
                return {"ok": True}
            if not cmd.window:
                raise HTTPException(400, "请从平台设置打开扫码窗口。")
            if cmd.action == "open":
                if win:
                    raise HTTPException(409, "NAS 浏览器正在使用，请关闭已有窗口或稍后再试。")
                folder = Path(tempfile.mkdtemp(prefix=".pending-", dir=self.root))
                win = self.current = Window(platform, cmd.window, folder)
                win.compact = cmd.compact and platform in ("douyin", "kuaishou")
                try:
                    await self.open_page(win)
                except BaseException as error:
                    await self.close_window()
                    if isinstance(error, asyncio.CancelledError):
                        raise
                    reason = next((code for code in ("ERR_NAME_NOT_RESOLVED", "ERR_CONNECTION_TIMED_OUT",
                                   "ERR_CONNECTION_RESET", "ERR_CERT", "ERR_CONNECTION_CLOSED",
                                   "ERR_BLOCKED_BY_CLIENT", "error while loading shared libraries",
                                   "Executable doesn't exist", "Permission denied", "ERR_ABORTED")
                                   if code in str(error)), type(error).__name__)
                    logging.warning("Official browser startup failed: %s", reason)
                    raise HTTPException(502, "平台官网未打开，请检查群晖网络后重试。") from None
            if not win or not win.private_to(platform, cmd.window):
                raise HTTPException(410, "该扫码窗口已关闭或超时，请重新打开。")
            if cmd.action == "cancel":
                await self.close_window()
                return {"ok": True}
            if cmd.action == "back" and not win.parents:
                raise HTTPException(409, "当前已在登录主页。")
            if win.parents and (cmd.action == "back" or not win.can_display()):
                child = win.page
                await win.return_to_parent()
                if not child.is_closed():
                    with suppress(Exception):
                        await child.close()
                if cmd.action not in ("view", "back"):
                    raise HTTPException(409, "验证窗口已关闭，请确认当前页面。")
            if cmd.action == "key":
                if not win.can_display():
                    raise HTTPException(409, "登录页正在切换，请稍后再试。")
                return await win.press_key(cmd.key)
            bili = platform == "bilibili"
            if cmd.action in ("expand", "compact"):
                if not win.compact:
                    raise HTTPException(400, "当前平台不支持切换显示。")
                win.expanded = cmd.action == "expand"
            if bili and cmd.action not in POINTER_ACTIONS:
                state = await win.check_bilibili(force=cmd.action in ("save", "check", "reload"))
                if cmd.action == "save" and not win.verified:
                    raise HTTPException(409, "哔哩哔哩尚未确认登录，请稍后重新检查。")
                if cmd.action == "check" and not win.verified:
                    message = ("暂时无法确认登录，请稍后重新检查。" if win.check_failed
                               else "哔哩哔哩尚未确认登录，请在手机上确认后重试。")
                    raise HTTPException(409, message)
                if state and cmd.action != "save" and (cmd.action != "reload" or win.verified):
                    return state
            if cmd.action == "reload":
                if win.parents:
                    await win.release()
                    await win.page.reload(wait_until="commit", timeout=16000)
                else:
                    await self.load_login(win)
            if not bili and cmd.action in ("view", "check", "save") and not win.parents and not win.pressed:
                if win.can_display() and await win.restricted():
                    win.verified = False
                    if cmd.action in ("check", "save"):
                        raise HTTPException(409, "小红书提示网络安全限制，本次未保存，原有账号不变。")
                else:
                    win.verified = await signed_in(win, confirm=cmd.action in ("check", "save"),
                                                   public_host=public_host)
                    if win.verified and cmd.action != "save":
                        return win.status("verified")
                if cmd.action in ("check", "save") and not win.verified:
                    raise HTTPException(409, "官网尚未确认登录，请完成扫码和安全验证。原有账号未更改。")
            page = win.page
            if not win.can_display() and not win.verified:
                if (win.compact and cmd.action in ("view", "open", "expand", "compact", "reload")
                        and page and not page.is_closed() and page.url == "about:blank"):
                    return win.status("checking")
                if bili:
                    if cmd.action in POINTER_ACTIONS:
                        raise HTTPException(409, "登录页已跳转，请等待确认。")
                    return win.status("checking")
                await self.close_window()
                raise HTTPException(410, "已离开平台官网，窗口已关闭。")
            if cmd.action in POINTER_ACTIONS:
                if win.verified:
                    raise HTTPException(409, "登录已确认，请保存。")
                return await win.pointer(cmd)
            if cmd.action == "click":
                if None in (cmd.x, cmd.y):
                    raise HTTPException(400, "请选择登录页内的按钮。")
                await page.mouse.click(cmd.x * WIDTH, cmd.y * HEIGHT)
            if cmd.action == "save":
                if self.resolve_lock.locked():
                    raise HTTPException(409, "正在解析作品，请稍后再保存。")
                if win.parents:
                    raise HTTPException(409, "请完成验证后返回登录主页再保存。")
                if not win.verified or win.pressed:
                    raise HTTPException(409, "请先完成官网登录并验证。")
                await self.close_window(save=True)
                return {"ok": True}
            phase = "manual"
            if win.compact:
                phase, qr = await stage(win)
                if win.page is not page or not win.can_display():
                    return win.status("checking")
                if not win.expanded and phase in ("loading", "waiting", "scanned", "expired", "interrupted"):
                    return {**win.status("live"), "phase": phase, "qr": qr}
            try:
                image = await page.screenshot(type="jpeg", quality=70 if win.pressed else 86, timeout=6000)
            except Exception:
                if bili:
                    return await win.check_bilibili() or win.status("checking")
                raise
            if not win.can_display() or (bili and httpx.URL(page.url).host != "passport.bilibili.com"):
                if bili:
                    return await win.check_bilibili() or win.status("checking")
                raise HTTPException(410, "请重新打开平台官网。")
            if cmd.action == "view":
                win.seen = True
            return {**win.status("live"), "host": httpx.URL(page.url).host,
                    "popup": bool(win.parents), "restricted": await win.restricted(),
                    "phase": phase, "expanded": win.expanded,
                    "frame": base64.b64encode(image).decode("ascii")}

    async def resolve(self, platform, source):
        if platform not in OFFICIAL or detect_platform(extract_share_url(source) or "") != platform:
            raise HTTPException(422)
        loop = asyncio.get_running_loop()
        async with self.resolve_lock:
            async with self.lock:
                profile = self.root / platform
                if not profile.is_dir():
                    raise HTTPException(409)
            context = await self.launch(profile)
            try:
                def query():
                    token = job_transport.set(lambda: BrowserPages(platform, context, loop))
                    try:
                        resolver = ResolverService()
                        try:
                            return resolver.resolve(source)
                        finally:
                            resolver.close()
                    finally:
                        job_transport.reset(token)
                media = await asyncio.to_thread(query)
                result = media.model_dump()
                for name in ("videoBackups", "audioBackups", "imageBackups"):
                    result[name] = getattr(media, name)
                return result
            except Exception:
                raise HTTPException(422) from None
            finally:
                await context.close()


portal = Portal(Path("/profiles"))


@asynccontextmanager
async def lifespan(app):
    os.umask(0o077)
    portal.prepare()
    timer = asyncio.create_task(portal.expire())
    try:
        yield
    finally:
        timer.cancel()
        with suppress(asyncio.CancelledError):
            await timer
        await portal.close_window()
        if portal.engine:
            await portal.engine.stop()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def local(request: Request, call_next):
    if request.headers.get("host") != "127.0.0.1:8766" or "origin" in request.headers:
        return JSONResponse({}, status_code=403)
    try:
        return await call_next(request)
    except Exception as error:
        logging.warning("Browser operation failed: %s", type(error).__name__)
        return JSONResponse({"detail": "平台官网暂时不可用，请刷新或重试。"}, status_code=502)


@app.post("/window/{platform}")
async def window(platform: str, body: WindowAction):
    return await portal.command(platform, body)


class CheckAccount(BaseModel):
    value: SecretStr = Field(min_length=1, max_length=32768)


@app.post("/verify/{platform}")
async def verify(platform: str, body: CheckAccount):
    return {"state": await portal.verify(platform, body.value.get_secret_value())}


class Work(BaseModel):
    source: str = Field(min_length=1, max_length=8192)


@app.post("/resolve/{platform}")
async def resolve(platform: str, body: Work):
    return await portal.resolve(platform, body.source)


@app.get("/ready")
async def ready():
    return {"status": "ok"}
