"""A short-lived Bilibili scan. No agent, browser profile or third-party QR service."""
import asyncio
import base64
import io
import re
import secrets
import time

import httpx
import segno
from fastapi import HTTPException

from .accounts import STATUS_URL, client_for_status, first_party_state, has_session, valid_header
from .store import Store

PASSPORT = "https://passport.bilibili.com/x/passport-login/web/qrcode/"


class BiliQR:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.clear()

    def clear(self):
        self.owner = self.key = self.picture = self.header = ""
        self.deadline = self.next_poll = 0.0
        self.state = "expired"

    def expire(self):
        if not self.lock.locked() and self.owner and self.deadline <= time.monotonic():
            self.clear()

    @staticmethod
    def fetch(path, key=""):
        with client_for_status("bilibili") as client:
            response = client.get(PASSPORT + path, params={"qrcode_key": key} if key else {})
            response.raise_for_status()
            result = response.json()
            if result.get("code") != 0 or not isinstance(result.get("data"), dict):
                raise ValueError()
            data = result["data"]
            if path == "generate":
                url, token = data["url"], data["qrcode_key"]
                target = httpx.URL(url)
                if (target.scheme != "https" or target.host not in {"account.bilibili.com", "passport.bilibili.com"} or
                        target.userinfo or target.port or len(url) > 1200 or
                        not re.fullmatch(r"[\w-]{8,128}", token)):
                    raise ValueError()
                buffer = io.BytesIO()
                segno.make_qr(url, error="m").save(buffer, kind="png", scale=6, border=4)
                return token, base64.b64encode(buffer.getvalue()).decode("ascii")
            status = data.get("code")
            if type(status) is not int:
                raise ValueError()
            if status != 0:
                return {86101: "waiting", 86090: "scanned", 86038: "expired"}[status], ""
            # Only keep cookies scoped to the Bilibili API. Never follow a callback
            # or use the refresh token / URL returned in the response body.
            req = client.build_request("GET", STATUS_URL["bilibili"])
            header = req.headers.get("cookie", "")
            if not valid_header(header) or not has_session(
                    "bilibili", (c.strip().split("=", 1) for c in header.rstrip("; ").split(";"))):
                raise ValueError()
            return "checking", header

    async def command(self, store: Store, action: str, owner: str):
        if not owner or action not in ("open", "view", "check", "save", "cancel", "reload"):
            raise HTTPException(400, "请重新打开扫码窗口。")
        async with self.lock:
            now = time.monotonic()
            if now >= self.deadline:
                self.clear()
            if self.owner and not secrets.compare_digest(owner, self.owner):
                if action == "open":
                    raise HTTPException(409, "另一台设备正在扫码，请稍后再试。")
                raise HTTPException(410, "二维码已失效，请重新打开。")
            if action == "cancel":
                self.clear()
                return {"ok": True}
            if not self.owner and action == "save":
                raise HTTPException(410, "本次登录已过期，请重新扫码。")
            if not self.owner and action not in ("open", "reload"):
                return {"state": "expired", "remaining": 0}
            try:
                if not self.owner or action == "reload":
                    key, picture = await asyncio.to_thread(self.fetch, "generate")
                    self.clear()
                    self.owner, self.key, self.picture = owner, key, picture
                    self.state = "waiting"
                    self.deadline, self.next_poll = time.monotonic() + 180, time.monotonic() + 1.8
                elif self.state in ("waiting", "scanned") and now >= self.next_poll:
                    self.next_poll = now + 1.8
                    self.state, self.header = await asyncio.to_thread(self.fetch, "poll", self.key)
                    if self.state in ("expired", "checking"):
                        self.picture = self.key = ""
                        if self.state == "checking":
                            self.deadline = time.monotonic() + 90
                            self.next_poll = 0.0
                if (self.state == "checking" and time.monotonic() >= self.next_poll
                        or self.state == "verified" and action == "save"):
                    self.state = "checking"
                    self.next_poll = time.monotonic() + 4
                    if await asyncio.to_thread(self.confirm, self.header):
                        self.state = "verified"
            except Exception:
                raise HTTPException(502, "哔哩哔哩暂时没有返回有效的扫码状态，请稍后重试。") from None
            if self.state == "expired" or time.monotonic() >= self.deadline:
                self.clear()
                if action == "save":
                    raise HTTPException(410, "本次登录已过期，请重新扫码。")
                return {"state": "expired", "remaining": 0}
            if action == "save":
                if self.state != "verified" or not self.header:
                    raise HTTPException(409, "请在哔哩哔哩 App 内确认登录并等待验证。")
                store.save_account("bilibili", "qr", self.header)
                self.clear()
                return {"ok": True}
            return {"state": self.state, "qr": self.picture,
                    "remaining": max(0, int(self.deadline - time.monotonic()))}

    @staticmethod
    def confirm(header):
        with client_for_status("bilibili") as client:
            response = client.get(STATUS_URL["bilibili"], headers={"Cookie": header})
            return response.status_code == 200 and first_party_state("bilibili", response.text) is True
