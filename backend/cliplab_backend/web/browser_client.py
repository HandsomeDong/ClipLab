"""Typed local IPC to the optional, unprivileged platform browser."""
from __future__ import annotations

import os
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..schemas import MediaSource
from ..services.media_web import MediaError, NAMES


class WindowAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["open", "view", "click", "down", "move", "up", "release",
                    "reload", "check", "save", "cancel", "remove", "back", "key", "expand", "compact"]
    compact: bool = False
    window: str = Field("", pattern=r"^[a-f0-9]{48}$|^$", repr=False)
    key: str = Field("", pattern=r"^([0-9]|Backspace)?$", repr=False)
    x: float | None = Field(None, ge=0, lt=1)
    y: float | None = Field(None, ge=0, lt=1)


class PlatformBrowser:
    """No arbitrary target, URL, headers, or account data cross the public API."""

    def __init__(self):
        self.enabled = os.environ.get("CLIPLAB_BROWSER") == "1"

    async def ready(self) -> bool:
        if not self.enabled or os.getenv("CLIPLAB_EMBEDDED_BROWSER") != "1":
            return True
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=1.5) as client:
                return (await client.get("http://127.0.0.1:8766/ready")).is_success
        except httpx.HTTPError:
            return False

    async def _post(self, path: str, body: dict, timeout: int = 40) -> httpx.Response:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8766", trust_env=False, timeout=timeout) as client:
            return await client.post(path, json=body)

    async def window(self, platform: str, command: WindowAction) -> dict:
        if not self.enabled or platform not in NAMES:
            raise HTTPException(404, "未开启平台官网浏览器。")
        try:
            response = await self._post("/window/" + platform, command.model_dump())
            if response.is_success:
                result = response.json()
                return {k: result[k] for k in ("ok", "frame", "host", "remaining", "state", "popup", "restricted",
                                                "phase", "qr", "expanded")
                        if k in result}
            if response.status_code in (400, 403, 409, 410, 422, 502, 503):
                detail = response.json().get("detail")
                if isinstance(detail, str):
                    raise HTTPException(response.status_code, detail)
        except (httpx.HTTPError, ValueError):
            pass
        raise HTTPException(503, "NAS 登录窗口暂时不可用，请检查 ClipLab 容器日志并重试。")

    async def verify(self, platform: str, value: str) -> str:
        if self.enabled and platform in NAMES and platform != "bilibili":
            try:
                response = await self._post("/verify/" + platform, {"value": value}, timeout=23)
                state = response.json().get("state") if response.is_success else None
                if state in ("verified", "guest", "restricted"):
                    return state
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
        return "unknown"

    async def resolve(self, platform: str, source: str) -> MediaSource:
        try:
            response = await self._post("/resolve/" + platform, {"source": source}, timeout=90)
            if response.is_success:
                result = MediaSource.model_validate(response.json())
                if result.platform == platform:
                    return result
            elif response.status_code == 409:
                raise MediaError("没有可用的平台登录，请在设置里重新扫码或切换为手动填写。")
            elif response.status_code == 422:
                raise MediaError("该作品未能解析，请确认链接、作品权限和平台登录状态。")
        except MediaError:
            raise
        except (httpx.HTTPError, ValueError):
            pass
        raise MediaError("无法使用 NAS 平台浏览器，请检查 ClipLab 容器日志或稍后重试。")
