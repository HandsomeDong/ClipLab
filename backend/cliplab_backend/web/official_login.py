"""Present the platform's QR when available. Keep verification inside its own page."""
from __future__ import annotations

import asyncio
import base64
import time
from contextlib import suppress
from urllib.parse import urlsplit

from .accounts import STATUS_URL, first_party_state, has_session

# No field values, account identifiers or challenge responses are returned.
MARKERS = r"""platform => {
    const visible = el => !!(el?.getClientRects().length && getComputedStyle(el).visibility !== 'hidden');
    const has = sel => [...document.querySelectorAll(sel)].some(visible);
    const text = document.body?.innerText || '';
    const signed = {
      douyin: '[data-e2e="user-avatar"], [data-e2e="user-info"] a[href*="/user/self"], [data-e2e="user-info"] img, [data-e2e="top-avatar"], [data-e2e="header-avatar"] img',
      kuaishou: '.header-avatar img, .user-avatar-wrapper img, .user-info .avatar, .user-avatar .avatar-img, .header-user-info img',
      xiaohongshu: '.side-bar .user a[href^="/user/profile/"], .side-bar a.user[href^="/user/profile/"]',
      tiktok: '[data-e2e="profile-icon"], [data-e2e="nav-profile"]'
    };
    const u = platform === 'xiaohongshu' && window.__INITIAL_STATE__?.user;
    return {
      signed: has(signed[platform]) || u?.loggedIn === true || u?.userInfo?.guest === false,
      challenge: /请完成下列验证|拖动.*拼图|请依次点击|请拖动滑块|请完成安全验证|拖动滑块|验证后继续/.test(text),
      sms: /短信验证|二次验证|安全手机|手机验证码|验证码已发送|重新发送|获取短信验证码|接收短信|获取验证码/.test(text)
            || has('input[autocomplete="one-time-code"],input[placeholder*="验证码"]'),
      expired: /二维码.*(过期|失效)|扫码已超时/.test(text),
      scanned: /已扫码|扫码成功|已扫描|请在手机上确认|请在.*[Aa][Pp][Pp].*确认登录/.test(text),
      scan: /扫码登录|扫一扫登录|打开.*(抖音|快手).*扫码|使用.*扫码登录/.test(text)
    };
}"""
QR = ('img[alt*="二维码"], img[alt*="扫码"], canvas[aria-label*="二维码"], '
      ':is(canvas,img):is([class*="qrcode" i],[id*="qrcode" i],[class*="qr-code" i]), '
      ':is([class*="qrcode" i],[class*="qr-code" i],[id*="qrcode" i],[data-e2e*="qrcode" i]) :is(canvas,img), '
      '[role="dialog"] canvas, [role="dialog"] img[src^="data:image/"]')


async def signed_in(win, *, confirm=False, public_host):
    """Require an account session AND first-party confirmation, never just a URL."""
    platform = win.platform
    try:
        cookies = await win.context.cookies([STATUS_URL[platform]])
        if not has_session(platform, ((c["name"], c["value"]) for c in cookies)):
            return False
        if win.can_display() and not win.parents:
            info = await win.page.evaluate(MARKERS, platform)
            if info.get("signed") and not info.get("challenge"):
                return True
        if confirm and await asyncio.to_thread(public_host, urlsplit(STATUS_URL[platform]).hostname):
            response = await win.context.request.get(STATUS_URL[platform], max_redirects=0, timeout=5500)
            try:
                if response.status == 200:
                    return first_party_state(platform, await response.text()) is True
            finally:
                await response.dispose()
    except Exception:
        return False
    return False


async def qr_image(frame, fallback):
    selector = QR + (', canvas, img[src^="data:image/"]' if fallback else "")
    elements = frame.locator(selector)
    for i in range(min(10, await elements.count())):
        candidate = elements.nth(i)
        box = await candidate.bounding_box(timeout=450)
        if (box and 108 <= box["width"] <= 380 and abs(box["width"] - box["height"]) < 10
                and await candidate.is_visible()):
            return base64.b64encode(await candidate.screenshot(type="png", timeout=1200)).decode("ascii")
    return None


async def stage(win):
    """A navigation to verification is not an instruction to reload the login page."""
    if win.parents:
        win.saw_verification = True
        return "verification", None
    if win.pressed:
        return "verification", None
    page = win.page
    start = urlsplit(page.url)
    if start.hostname not in (win.platform + ".com", "www." + win.platform + ".com"):
        return "verification", None
    items = []
    for frame in page.frames[:12]:
        with suppress(Exception):
            info = await frame.evaluate(MARKERS, win.platform)
            if info.get("challenge"):
                return "challenge", None
            if frame is page.main_frame or (urlsplit(frame.url).hostname or "").endswith("." + win.platform + ".com"):
                items.append((frame, info))
    if any(info.get("expired") for _, info in items):
        return "expired", None
    sms = any(info.get("sms") for _, info in items)
    if sms and (win.saw_scan or not any(info.get("scan") for _, info in items)):
        win.saw_verification = True
        return "sms", None
    if any(info.get("scanned") for _, info in items):
        win.saw_scan = True
        return "scanned", None
    if not win.expanded:
        for frame, info in items:
            with suppress(Exception):
                image = await qr_image(frame, info.get("scan"))
                if image:
                    if win.saw_verification or win.saw_scan:
                        return "interrupted", None
                    return "waiting", image
    if sms:
        return "sms", None
    if not win.expanded and not win.tried_login and not win.saw_scan and not win.saw_verification:
        if time.monotonic() - win.opened < 7:
            # Only show the site's login dialog. Never send an SMS or act on a challenge.
            with suppress(Exception):
                button = page.get_by_text("登录", exact=True).first
                if await button.is_visible():
                    win.tried_login = True
                    await button.click(timeout=1100)
            return "loading", None
    return "manual", None
