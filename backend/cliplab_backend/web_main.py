"""ClipLab Web. Run as a single ASGI worker, never mount the desktop API here."""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import tempfile
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .services.media_web import NAMES
from .services.resolver import ResolverService
from .web.accounts import require_account, valid_header
from .web.bili_qr import BiliQR
from .web.browser_client import WindowAction
from .web.pairing import ImportEnvelope, PairAction, Pairing, housekeeping
from .web.queue import Downloads
from .web.store import Preferences, Store, digest, password_hash


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Inputs):
    password: SecretStr = Field(min_length=1, max_length=256)
    setupCode: SecretStr | None = Field(None, max_length=128)


class PasswordChange(Inputs):
    password: SecretStr = Field(min_length=1, max_length=256)
    newPassword: SecretStr = Field(min_length=10, max_length=256)


class Submission(Inputs):
    shareUrl: str = Field("", max_length=8192)
    shareUrls: list[str] = Field(default_factory=list, max_length=20)


class PlatformCookie(Inputs):
    value: SecretStr = Field(max_length=32768)
    verify: bool = False


def check_directories(directories: tuple[Path, ...], require_mounts: bool):
    paths = [p.resolve() for p in directories]
    if any(p.is_relative_to(other) or other.is_relative_to(p)
           for i, p in enumerate(paths) for other in paths[:i]):
        raise RuntimeError("请将素材、数据、密钥分别挂载到互不嵌套的目录。")
    if require_mounts:
        # ismount() misses bind mounts on the same filesystem.
        mounts = {re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])
                  for line in Path("/proc/self/mountinfo").read_text().splitlines()}
        for path in paths:
            if str(path) not in mounts:
                raise RuntimeError(f"没有挂载 {path}。请在容器的存储空间设置中将 NAS 文件夹映射到 {path}。")
    for path in paths:
        try:
            if not require_mounts:
                path.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path, prefix=".cliplab-check-") as probe:
                probe.write(b"ok")
                probe.flush()
        except OSError as error:
            raise RuntimeError(
                f"{path} 不可写，请检查 NAS 文件夹读写权限、PUID/PGID、附加组与可用空间。"
            ) from error


def create_app(*, data: Path | None = None, keys: Path | None = None, downloads: Path | None = None,
               static: Path | None = None, resolver_factory=ResolverService, start_worker: bool = True):
    base = Path(__file__).resolve().parents[2]
    data = data or Path(os.getenv("CLIPLAB_APP_DATA", base / "web-data"))
    keys = keys or Path(os.getenv("CLIPLAB_KEY_DIR", base / "web-keys"))
    downloads = downloads or Path(os.getenv("CLIPLAB_DOWNLOAD_DIR", base / "web-downloads"))
    static = static or Path(os.getenv("CLIPLAB_STATIC_DIR", base / "web-dist"))
    origin = os.getenv("CLIPLAB_ORIGIN", "").strip().rstrip("/")
    auth_mode = os.getenv("CLIPLAB_AUTH", "password").strip().lower()
    if auth_mode not in {"none", "password"}:
        raise ValueError("CLIPLAB_AUTH 只支持 password 或 none。")
    password_required = auth_mode == "password"
    session_key = "cliplab_web"
    lifetime = 30 * 86400
    failures: deque[float] = deque()
    login_lock = asyncio.Lock()
    store: Store
    queue: Downloads
    pairing: Pairing
    bili: BiliQR

    @asynccontextmanager
    async def lifespan(app):
        nonlocal store, queue, pairing, bili
        check_directories((downloads, data, keys), os.getenv("CLIPLAB_REQUIRE_MOUNTS") == "1")
        store = app.state.store = Store(data, keys, password_required=password_required)
        queue = app.state.queue = Downloads(store, downloads, resolver_factory)
        pairing, bili = Pairing(data), BiliQR()
        cleanup = asyncio.create_task(housekeeping(pairing, bili))
        worker = asyncio.create_task(queue.run()) if start_worker else None
        app.state.worker = worker
        try:
            yield
        finally:
            cleanup.cancel()
            await asyncio.gather(cleanup, return_exceptions=True)
            pairing.clear()
            bili.clear()
            queue.stop()
            if worker:
                await worker
            store.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    account = APIRouter()

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # Do not reflect submitted passwords, logins or signed links in validation errors.
        return JSONResponse({"detail": "请检查输入内容、长度和参数范围。"}, status_code=422)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        headers = request.headers
        if request.method == "POST":
            length = headers.get("content-length", "")
            if not length.isdigit() or int(length) > 200_000:
                return JSONResponse({"detail": "请求过大或缺少长度。"}, status_code=413)
            media_type = headers.get("content-type", "").split(";")[0].strip().lower()
            if request.url.path == "/share-target":
                if media_type != "application/x-www-form-urlencoded" or int(length) > 32768:
                    return Response(status_code=415)
            else:
                expected = origin or f"{request.url.scheme}://{headers.get('host')}"
                if headers.get("origin", expected) != expected or headers.get("sec-fetch-site") == "cross-site":
                    return JSONResponse({"detail": "来源不匹配，请检查 CLIPLAB_ORIGIN。"}, status_code=403)
                if media_type != "application/json":
                    return JSONResponse({"detail": "仅支持 JSON 请求。"}, status_code=415)
                if headers.get("x-cliplab") != "web" and "authorization" not in headers:
                    return JSONResponse({"detail": "缺少请求标识。"}, status_code=403)
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                                       "base-uri 'none'; form-action 'self'; img-src 'self' data:",
        })
        return response

    def can_access(request: Request) -> bool:
        return not password_required or store.logged_in(request.cookies.get(session_key, ""))

    async def session(request: Request):
        if not can_access(request):
            raise HTTPException(401, "请先登录。")

    private = [Depends(session)]

    @app.get("/api/health")
    async def health():
        if app.state.worker and app.state.worker.done():
            raise HTTPException(503, "下载队列已停止。")
        if not await queue.browser.ready():
            raise HTTPException(503, "内置浏览器服务暂时不可用。")
        return {"status": "ok"}

    @app.get("/api/session")
    async def whoami(request: Request):
        if not password_required:
            return {"authenticated": True, "setup": False, "passwordless": True}
        return {"authenticated": can_access(request), "setup": not store.get("password")}

    async def verify(password: str, setup: str = ""):
        now = time.monotonic()
        while failures and failures[0] < now - 60:
            failures.popleft()
        if len(failures) >= 8:
            raise HTTPException(429, "尝试过于频繁，请稍后再试。")
        saved = store.get("password")
        if saved:
            hashed = await asyncio.to_thread(password_hash, password, saved.split(":")[0])
            valid = secrets.compare_digest(saved, hashed)
        else:
            valid = secrets.compare_digest(store.setup.read_bytes().strip(), setup.strip().encode())
        if not valid:
            failures.append(now)
            raise HTTPException(401, "访问密码或初始化码错误。")
        failures.clear()

    @account.post("/api/login")
    async def login(payload: Credentials, request: Request, response: Response):
        password = payload.password.get_secret_value()
        async with login_lock:
            await verify(password, payload.setupCode.get_secret_value() if payload.setupCode else "")
            if not store.get("password"):
                if len(password.strip()) < 10:
                    raise HTTPException(400, "请设置至少 10 位的访问密码。")
                store.set("password", await asyncio.to_thread(password_hash, password))
                store.setup.unlink(missing_ok=True)
            token = secrets.token_urlsafe(32)
            with store.db:
                store.db.execute("INSERT INTO sessions VALUES (?,?)", (digest(token), time.time() + lifetime))
            response.set_cookie(session_key, token, max_age=lifetime, httponly=True, samesite="strict",
                                secure=origin.startswith("https://") or request.url.scheme == "https")
        return {"ok": True}

    @account.post("/api/logout", dependencies=private)
    async def logout(request: Request, response: Response):
        with store.db:
            store.db.execute("DELETE FROM sessions WHERE token=?", (digest(request.cookies[session_key]),))
        response.delete_cookie(session_key)
        return {"ok": True}

    @account.post("/api/password", dependencies=private)
    async def change_password(body: PasswordChange, response: Response):
        async with login_lock:
            await verify(body.password.get_secret_value())
            new = body.newPassword.get_secret_value()
            if len(new.strip()) < 10:
                raise HTTPException(400, "请设置至少 10 位的访问密码。")
            hashed = await asyncio.to_thread(password_hash, new)
            with store.db:
                store.db.execute("UPDATE config SET value=? WHERE name='password'", (hashed,))
                store.db.execute("DELETE FROM sessions")
                store.db.execute("DELETE FROM config WHERE name='shortcut'")
            response.delete_cookie(session_key)
        return {"ok": True}

    @app.get("/api/settings", dependencies=private)
    async def settings():
        disk = shutil.disk_usage(downloads)
        return {"preferences": store.preferences, "free": disk.free, "total": disk.total,
                "cookies": {p: bool(store.get("cookie_" + p)) for p in NAMES},
                "browser": queue.browser.enabled,
                "profiles": {p: bool(store.get("browser_" + p)) for p in NAMES},
                "accounts": {p: store.account(p) for p in NAMES},
                "tokenSet": bool(store.get("shortcut")), "directory": downloads.name}

    @app.post("/api/settings/login/{platform}", dependencies=private)
    async def platform_login(platform: str, command: WindowAction):
        result = await queue.browser.window(platform, command)
        if command.action in ("save", "remove") and result.get("ok") is True:
            store.save_account(platform, "browser" if command.action == "save" else "remove_browser")
        return result

    @app.post("/api/settings/bili-qr", dependencies=private)
    async def bili_qr(command: WindowAction):
        return await bili.command(store, command.action, command.window)

    @app.post("/api/settings/pair/{platform}", dependencies=private)
    async def pair(platform: str, body: PairAction, request: Request):
        # Never trust forwarded headers for the local-only code display.
        local = (request.client is not None and request.client.host in ("127.0.0.1", "::1")
                 and request.url.hostname in ("localhost", "127.0.0.1", "::1")
                 and not any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-real-ip"))
                 and os.getenv("CLIPLAB_REQUIRE_MOUNTS") != "1")
        return pairing.command(platform, body, local)

    @app.post("/api/pair/import")
    async def receive_pair(body: ImportEnvelope):
        # Authorized by a single-use encrypted envelope, never by a shortcut token.
        return await pairing.receive(body, store, verify_import)

    async def verify_import(platform: str, value: str):
        await require_account(platform, value, queue.browser)

    @app.post("/api/settings/use/{platform}/{method}", dependencies=private)
    async def select_account(platform: str, method: str):
        if platform not in NAMES or method not in ("browser", "cookie"):
            raise HTTPException(404)
        if not store.get(method + "_" + platform) or (method == "browser" and not queue.browser.enabled):
            raise HTTPException(409, "该登录方式不可用。")
        store.set("active_" + platform, method)
        return {"ok": True}

    @app.post("/api/settings", dependencies=private)
    async def save_settings(body: Preferences):
        store.set("preferences", body.model_dump_json())
        store.preferences = body
        store.prune()
        queue.wake.set()
        queue.changed()
        return {"ok": True}

    @app.post("/api/settings/cookies/{platform}", dependencies=private)
    async def save_cookie(platform: str, body: PlatformCookie):
        if platform not in NAMES:
            raise HTTPException(404)
        text = body.value.get_secret_value().strip()
        if text and not valid_header(text):
            raise HTTPException(400, "Cookie 格式有误，请粘贴单行的 name=value 内容。")
        if text and (body.verify or store.account(platform)):
            await verify_import(platform, text)
        store.save_account(platform, "manual", text)
        return {"ok": True}

    @account.post("/api/token/{action}", dependencies=private)
    async def token(action: str):
        if action not in ("create", "revoke"):
            raise HTTPException(404)
        token = secrets.token_urlsafe(32) if action == "create" else ""
        store.set("shortcut", digest(token) if token else "")
        return {"token": token}

    @app.post("/api/tasks/download")
    async def submit(request: Request, body: Submission):
        authorization = request.headers.get("authorization")
        if authorization is not None:
            if not authorization.startswith("Bearer ") or not secrets.compare_digest(
                    store.get("shortcut"), digest(authorization[7:])):
                raise HTTPException(401, "提交令牌无效或已撤销。")
        else:
            await session(request)
        items = body.shareUrls or [body.shareUrl]
        if (body.shareUrls and body.shareUrl) or any(len(text) > 8192 or not text.strip() for text in items):
            raise HTTPException(400, "每次最多 20 条，每条 1 至 8192 个字符。")
        tasks, failed = [], []
        for index, text in enumerate(items):
            try:
                tasks.append(queue.enqueue(text))
            except ValueError as exc:
                failed.append({"index": index, "error": str(exc)})
        message = f"已提交 {len(tasks)} 条" if tasks else "没有新任务"
        if failed:
            message += "。" + failed[0]["error"]
        return {"tasks": tasks, "failed": failed, "message": message}

    @app.get("/api/tasks", dependencies=private)
    async def tasks(status: str = "", platform: str = "", limit: int = Query(50, ge=1, le=100),
                    offset: int = Query(0, ge=0)):
        counts = {r[0]: r[1] for r in store.db.execute("SELECT status,count(*) FROM jobs GROUP BY status")}
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        counts["today"] = store.db.execute(
            "SELECT count(*) FROM jobs WHERE status='succeeded' AND updated>=?", (today,)).fetchone()[0]
        recent = status == "today"
        rows = store.tasks("succeeded" if recent else status, platform, limit, offset, today if recent else 0)
        return {"tasks": rows, "counts": counts, "paused": queue.paused}

    @app.post("/api/tasks/{job_id}/{action}", dependencies=private)
    async def job_action(job_id: str, action: str):
        if action not in ("cancel", "retry"):
            raise HTTPException(404)
        try:
            (queue.cancel if action == "cancel" else queue.retry)(job_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"ok": True}

    @app.post("/api/history/clear", dependencies=private)
    async def clear_history():
        with store.db:
            store.db.execute("DELETE FROM jobs WHERE status IN ('failed','canceled','succeeded')")
        queue.changed()
        return {"ok": True}

    @app.get("/api/events", dependencies=private)
    async def events(request: Request):
        async def stream():
            event = asyncio.Event()
            queue.listeners.add(event)
            try:
                yield "data: refresh\n\n"
                while can_access(request):
                    try:
                        await asyncio.wait_for(event.wait(), timeout=20)
                        await asyncio.sleep(0.25)
                        event.clear()
                        yield "data: refresh\n\n"
                    except TimeoutError:
                        yield ": heartbeat\n\n"
            finally:
                queue.listeners.discard(event)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.post("/share-target")
    async def share_target(request: Request):
        # Android sends a form POST. Fill a draft only, never queue without confirmation.
        fields = parse_qs((await request.body()).decode("utf8", "replace"))
        text = "\n".join(fields.get("url", []) + fields.get("text", []) + fields.get("title", []))
        return RedirectResponse("/#share=" + quote(text[:8192], safe=""), status_code=303)

    if password_required:
        app.include_router(account)
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True))
    return app


app = create_app()
