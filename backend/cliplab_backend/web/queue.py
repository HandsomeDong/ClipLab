from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from cliplab_backend.schemas import PlatformCookies
from cliplab_backend.services.douyin import DouyinVisibilityError
from cliplab_backend.services.download_utils import unique_path
from cliplab_backend.services.media_web import (
    NAMES, MediaError, detect_platform, display_link, extract_share_url, job_transport,
)
from cliplab_backend.services.resolver import ResolverService
from .browser_client import PlatformBrowser
from .network import PublicTransport
from .store import Store


class StopDownload(MediaError):
    pass


def checked_folder(root: Path, relative: str) -> Path:
    directory = root
    for part in Path(relative).parts:
        if part in ("..", ".") or Path(part).anchor:
            raise MediaError("无效的下载目录。")
        directory /= part
        if directory.is_symlink() or directory.resolve() != directory:
            raise MediaError("保存目录不能是符号链接，请检查挂载目录。")
        directory.mkdir(exist_ok=True)
    return directory


class Downloads:
    """SQLite is the queue. Exactly one scheduler per data volume, up to three I/O jobs."""

    def __init__(self, store: Store, root: Path, resolver_factory=ResolverService):
        self.store, self.root = store, root.resolve()
        self.factory = resolver_factory
        self.browser = PlatformBrowser()
        self.active: dict[str, asyncio.Task] = {}
        self.wake = asyncio.Event()
        self.stopping = threading.Event()
        self.listeners: set[asyncio.Event] = set()
        self.paused = ""

    def changed(self):
        for listener in self.listeners:
            listener.set()

    def enqueue(self, text: str) -> dict:
        source = extract_share_url(text) or ""
        platform = detect_platform(source)
        if platform not in NAMES:
            raise ValueError("未找到支持的作品链接，请粘贴完整分享文案。")
        link = display_link(source)
        count = self.store.db.execute("SELECT count(*) FROM jobs WHERE status IN ('running','queued')").fetchone()[0]
        if count >= 200:
            raise ValueError("已有 200 个任务等待处理，请稍后再提交。")
        layout = self.store.preferences.layout
        folder = "" if layout == "flat" else NAMES[platform]
        if layout == "month":
            folder += datetime.now().strftime("/%Y-%m")
        job_id = str(uuid4())
        self.store.insert(job_id, platform, link, source, folder)
        self.wake.set()
        self.changed()
        return {"id": job_id, "status": "queued", "duplicate": False}

    def cancel(self, job_id: str):
        job = self.store.job(job_id)
        if not job or job["status"] != "queued":
            raise ValueError("仅可取消正在排队的任务。")
        self.store.update(job_id, status="canceled", source=None)
        self.changed()

    def retry(self, job_id: str):
        job = self.store.job(job_id)
        if not job or job["status"] not in ("failed", "canceled", "succeeded"):
            raise ValueError("此任务无法重新提交。")
        if job["status"] == "succeeded":
            # Keep the earlier file and history entry. A repeat uses today's folder settings.
            self.enqueue(job["link"])
            return
        self.store.update(job_id, status="queued", progress=0, message="", path="", bytes=0,
                          source=job["source"] or self.store.encrypt(job["link"]))
        self.wake.set()
        self.changed()

    def check_space(self):
        if self.stopping.is_set():
            raise StopDownload("正在停止服务。")
        if shutil.disk_usage(self.root).free < self.store.preferences.reserveGB * 1024**3:
            raise StopDownload("剩余空间低于设置的预留值，下载已暂停。")

    def recover(self):
        for row in self.store.db.execute("SELECT * FROM jobs WHERE status='running'").fetchall():
            # If publication completed just before a power loss, do not download the file twice.
            target = self.root / row["path"]
            if row["path"] and target.exists() and target.resolve().is_relative_to(self.root):
                self.store.update(row["id"], status="succeeded", progress=100, source=None)
            else:
                self.store.update(row["id"], status="queued", path="", progress=0, message="等待恢复")

    async def run(self):
        self.recover()
        next_prune = time.monotonic() + 3600
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                if time.monotonic() > next_prune:
                    self.store.prune()
                    next_prune = time.monotonic() + 3600
                old_pause = self.paused
                try:
                    self.check_space()
                    self.paused = ""
                except (StopDownload, OSError) as exc:
                    self.paused = str(exc) if isinstance(exc, StopDownload) else "下载目录不可用，请检查挂载。"
                if old_pause != self.paused:
                    self.changed()
                while not self.paused and len(self.active) < self.store.preferences.concurrency:
                    row = self.store.db.execute(
                        "SELECT * FROM jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1"
                    ).fetchone()
                    if not row:
                        break
                    key = row["id"]
                    self.store.update(key, status="running", message="", progress=2)
                    self.active[key] = asyncio.create_task(self.process(row))
                    self.changed()
            except Exception as exc:
                logging.error("Queue unavailable: %s", type(exc).__name__)
                self.paused = "任务队列不可用，请检查数据库和存储空间。"
                self.changed()
            try:
                await asyncio.wait_for(self.wake.wait(), 15)
            except TimeoutError:
                pass
        await asyncio.gather(*self.active.values(), return_exceptions=True)

    def stop(self):
        self.stopping.set()
        self.wake.set()

    def progress(self, key: str, value: int):
        if key in self.active:
            self.store.update(key, progress=min(99, value))
            self.changed()

    async def process(self, job):
        key = job["id"]
        loop = asyncio.get_running_loop()
        last_check = 0.0

        def check():
            nonlocal last_check
            if self.stopping.is_set() or time.monotonic() - last_check > 1:
                self.check_space()
                last_check = time.monotonic()

        def report(value):
            loop.call_soon_threadsafe(self.progress, key, value)

        token = job_transport.set(lambda: PublicTransport(check))
        resolver = None
        try:
            directory = checked_folder(self.root, job["folder"])
            resolver = await asyncio.to_thread(self.factory)
            platform = job["platform"]
            source = self.store.decrypt(job["source"])
            if self.store.account(platform) == "browser":
                if not self.browser.enabled:
                    raise MediaError("当前选用了扫码会话，请启用浏览器或在设置中切换登录方式。")
                # The browser resolves the item in its own profile. The downloader
                # receives media metadata only, never browser credentials.
                cookies = PlatformCookies()
                media = await self.browser.resolve(platform, source)
            else:
                cookies = PlatformCookies(**{platform + "Cookie": self.store.cookie(platform)})
                media = await asyncio.to_thread(resolver.resolve, source, cookies=cookies)
            self.store.update(key, title=media.title.strip()[:200], progress=10)
            self.changed()
            with tempfile.TemporaryDirectory(prefix=".cliplab-", dir=directory) as temp:
                result = await asyncio.to_thread(resolver.download_result, media, temp, report, cookies)
                self.check_space()
                source_path = Path(result.path)
                if source_path.resolve().parent != Path(temp).resolve() or source_path.is_symlink():
                    raise MediaError("下载临时路径异常。")
                album = source_path.is_dir()
                size = sum(f.stat().st_size for f in source_path.iterdir()) if album else source_path.stat().st_size
                if not size:
                    raise MediaError("平台未返回完整文件。")
                # No await between destination selection and publication. Workers cannot overwrite one another.
                checked_folder(self.root, job["folder"])
                target = unique_path(directory, source_path.name if album else source_path.stem,
                                     "" if album else source_path.suffix)
                self.store.update(key, path=target.relative_to(self.root).as_posix(), bytes=size,
                                  message=result.warning or "")
                source_path.rename(target)
                self.store.update(key, status="succeeded", progress=100, source=None)
        except Exception as exc:
            if self.stopping.is_set() or isinstance(exc, StopDownload):
                self.store.update(key, status="queued", progress=0, path="", message="等待恢复")
            else:
                message = "处理失败，请检查链接、网络和平台登录状态。"
                if isinstance(exc, (MediaError, DouyinVisibilityError)):
                    message = str(exc) if self.browser.enabled else str(exc).replace("扫码或填写", "填写")
                elif isinstance(exc, OSError):
                    message = "保存失败，请检查挂载目录的写入权限和剩余空间。"
                else:
                    logging.warning("Task failed: %s", type(exc).__name__)
                self.store.update(key, status="failed", path="", message=message)
        finally:
            job_transport.reset(token)
            self.active.pop(key, None)
            self.wake.set()
            self.changed()
            if resolver is not None:
                resolver.close()
