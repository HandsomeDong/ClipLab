"""One user-selected platform per transfer. The one-time key stays off the LAN."""
from __future__ import annotations

import asyncio
import base64
import binascii
import re
import secrets
import time
from pathlib import Path
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..services.media_web import NAMES
from .accounts import valid_header
from .store import Store, private_file


class PairAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "view", "cancel"]
    window: str = Field(pattern=r"^[a-f0-9]{48}$", repr=False)


class ImportEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(pattern=r"^[a-f0-9]{32}$")
    payload: SecretStr = Field(min_length=40, max_length=44000)


class Pairing:
    def __init__(self, directory: Path):
        self.directory = directory
        self.filename = None
        self.clear()
        # A server restart invalidates outstanding tickets. Only unlink our
        # randomly named single-use files, never user-provided paths.
        for p in directory.glob("cliplab-pair-*.txt"):
            if re.fullmatch(r"cliplab-pair-[0-9a-f]{32}\.txt", p.name) and p.is_file() and not p.is_symlink():
                p.unlink(missing_ok=True)

    def discard_key(self):
        self.key = b""
        if self.filename:
            self.filename.unlink(missing_ok=True)
            self.filename = None

    def clear(self):
        self.discard_key()
        self.owner = self.platform = self.ticket = ""
        self.state = "expired"
        self.deadline = 0.0

    def expire(self):
        if self.owner and self.deadline <= time.monotonic():
            self.clear()

    def command(self, platform: str, cmd: PairAction, local: bool):
        if platform not in NAMES:
            raise HTTPException(404)
        self.expire()
        same = self.platform == platform and secrets.compare_digest(self.owner, cmd.window)
        if cmd.action == "start":
            if self.state in ("waiting", "checking") and not same:
                raise HTTPException(409, "已有配对在进行，请完成或取消后再试。")
            if self.state == "checking":
                raise HTTPException(409, "正在确认登录，请稍候。")
            self.clear()
            self.platform, self.owner = platform, cmd.window
            self.ticket, self.key = secrets.token_hex(16), secrets.token_bytes(32)
            self.deadline, self.state = time.monotonic() + 300, "waiting"
            code = "CL1." + platform + "." + self.ticket + "." + base64.urlsafe_b64encode(self.key).decode().rstrip("=")
            if local:
                return {"state": self.state, "remaining": 300, "code": code}
            # The web UI is commonly passwordless HTTP. Only someone with
            # independent File Station access can obtain the pairing key.
            path = self.directory / ("cliplab-pair-" + self.ticket + ".txt")
            try:
                private_file(path, code.encode())
                self.filename = path
            except OSError:
                self.clear()
                raise HTTPException(503, "无法在 data 目录创建临时配对文件。") from None
            return {"state": self.state, "remaining": 300, "file": path.name}
        if not same:
            return {"state": "expired", "remaining": 0}
        if cmd.action == "cancel":
            self.clear()
        return {"state": self.state, "remaining": max(0, int(self.deadline - time.monotonic()))}

    async def receive(self, body: ImportEnvelope, store: Store, verify):
        self.expire()
        if self.state != "waiting" or not secrets.compare_digest(body.ticket, self.ticket):
            raise HTTPException(410, "配对已结束或过期。")
        platform, ticket, key = self.platform, self.ticket, self.key
        aad = f"ClipLab/pair/v1/{platform}/{ticket}".encode()
        try:
            blob = base64.b64decode(body.payload.get_secret_value(), validate=True)
            value = AESGCM(key).decrypt(blob[:12], blob[12:], aad).decode("ascii")
            if not valid_header(value):
                raise ValueError()
        except (InvalidTag, ValueError, binascii.Error):
            raise HTTPException(400, "配对信息不正确。") from None
        # Consume before the first await to reject concurrent replays.
        self.state = "checking"
        self.discard_key()
        try:
            await verify(platform, value)
            self.expire()
            if self.ticket != ticket or self.state != "checking":
                raise HTTPException(410, "配对已取消或过期。")
            store.save_account(platform, "desktop", value)
            self.state = "saved"
        finally:
            if self.ticket == ticket and self.state == "checking":
                self.state = "failed"
        nonce = secrets.token_bytes(12)
        receipt = nonce + AESGCM(key).encrypt(nonce, b"saved", aad + b"/result")
        return {"receipt": base64.b64encode(receipt).decode()}


async def housekeeping(*sessions):
    while True:
        await asyncio.sleep(2)
        for session in sessions:
            session.expire()
