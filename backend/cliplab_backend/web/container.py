"""Linux image entry point. Only the small supervisor needs to change identity.

The two ASGI workers run as unprivileged processes. Tini reaps orphaned Chromium
processes. Stop the queue before closing the browser it may still be using.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


@dataclass(frozen=True)
class Identity:
    uid: int
    gid: int
    groups: tuple[int, ...] = ()


def number(name: str, value: str) -> int:
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**31:
        raise ValueError(f"{name} 必须是大于零的数字 ID，禁止使用 root。")
    return int(value)


def web_identity(env: dict[str, str], groups: list[int]) -> Identity:
    uid = number("PUID", env.get("PUID", "10001"))
    gid = number("PGID", env.get("PGID", "10001"))
    extra = {group for group in groups if group > 0}
    if env.get("CLIPLAB_EXTRA_GID"):
        extra.add(number("CLIPLAB_EXTRA_GID", env["CLIPLAB_EXTRA_GID"]))
    return Identity(uid, gid, tuple(sorted(extra - {gid})))


def browser_identity(owner: int) -> Identity:
    # 0.2.2–0.2.4 created private profiles as 10001. Never chown existing
    # files, inherit NAS groups or accept arbitrary IDs from a bind mount.
    uid = 10001 if owner == 10001 else 10002
    return Identity(uid, uid)


def start(browser: bool, identity: Identity | None, embedded: bool) -> subprocess.Popen:
    env = os.environ.copy()
    if browser:
        target, host, port = "web.portal", "127.0.0.1", "8766"
        env = {k: env[k] for k in (
            "PATH", "LANG", "TZ", "PYTHONPATH", "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE",
            "PLAYWRIGHT_BROWSERS_PATH",
        ) if k in env}
        env["HOME"] = "/tmp"
    else:
        target, host, port = "web_main", "0.0.0.0", "8765"
        if embedded:
            env.update(CLIPLAB_BROWSER="1", CLIPLAB_EMBEDDED_BROWSER="1")
    command = [
        sys.executable, "-m", "uvicorn", f"cliplab_backend.{target}:app",
        "--host", host, "--port", port, "--workers", "1",
        "--no-proxy-headers", "--no-access-log", "--timeout-graceful-shutdown", "5",
    ]
    options = {}
    if identity is not None:
        options = dict(user=identity.uid, group=identity.gid, extra_groups=identity.groups)
    return subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, **options)


def stop(child: subprocess.Popen | None, timeout: int) -> None:
    if child is None or child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def main() -> int:
    stopping = False

    def shutdown(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    web = browser = None
    # Older two-service Compose projects explicitly supply user: + CLIPLAB_BROWSER=1.
    # Keep their sidecar in charge of 8766 until they adopt the single-service YAML.
    root = os.getuid() == 0
    identity = web_identity(dict(os.environ), os.getgroups()) if root else None
    mode = os.environ.get("CLIPLAB_BROWSER", "auto")
    if mode not in {"auto", "0", "1"}:
        raise ValueError("CLIPLAB_BROWSER 仅支持 auto、0 或 1。")
    embedded = mode != "0" and (root or mode != "1")
    try:
        if embedded:
            principal = browser_identity(Path("/profiles").stat().st_uid) if root else None
            browser = start(True, principal, True)
            # A restored queue can immediately use a saved browser login.
            opener = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 45
            while not stopping:
                if browser.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("内置浏览器服务启动失败，请检查 /profiles 卷的读写权限。")
                try:
                    with opener.open("http://127.0.0.1:8766/ready", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(0.2)
        if stopping:
            return 0
        web = start(False, identity, embedded)
        while not stopping:
            if web.poll() is not None or (browser is not None and browser.poll() is not None):
                print("ClipLab 服务意外退出，停止容器，请检查上方日志。", file=sys.stderr)
                return 1
            time.sleep(0.25)
        return 0
    finally:
        stop(web, 58)
        stop(browser, 12)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"ClipLab 启动错误：{exc}")
