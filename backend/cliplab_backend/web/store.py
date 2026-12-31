from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout: Literal["flat", "platform", "month"] = "platform"
    concurrency: int = Field(1, ge=1, le=3)
    reserveGB: int = Field(5, ge=0, le=10000)
    retentionDays: int = Field(90, ge=1, le=3650)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**17, r=8, p=1, maxmem=192 << 20)
    return salt + ":" + key.hex()


def private_file(path: Path, data: bytes) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)


class Store:
    """Only the web event loop accesses this connection. Jobs run blocking I/O off-loop."""

    def __init__(self, data: Path, keys: Path, *, password_required: bool = True):
        data.mkdir(parents=True, exist_ok=True)
        keys.mkdir(parents=True, exist_ok=True)
        self.setup = data / "setup-code.txt"
        self.path = data / "web.sqlite3"
        key = keys / "cliplab.key"
        if not key.exists():
            if self.path.exists() and self.path.stat().st_size:
                raise RuntimeError("缺少原有的 cliplab.key，请重新挂载密钥目录。")
            private_file(key, Fernet.generate_key())
        self.cipher = Fernet(key.read_bytes().strip())
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS config (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, expires REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, platform TEXT NOT NULL, link TEXT NOT NULL,
                source TEXT, mediaKey TEXT, folder TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued', progress INTEGER NOT NULL DEFAULT 0,
                title TEXT NOT NULL DEFAULT '', path TEXT NOT NULL DEFAULT '',
                bytes INTEGER NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL, updated REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_status ON jobs(status, created);
        """)
        try:
            if self.get("check"):
                self.decrypt(self.get("check"))
            else:
                self.set("check", self.encrypt("cliplab"))
        except InvalidToken:
            self.db.close()
            raise RuntimeError("密钥与数据库不匹配，请恢复对应的 cliplab.key。") from None
        if not password_required:
            # Retire any unused enrollment code from a previous protected installation.
            # Keep the password hash and encrypted application data intact.
            self.setup.unlink(missing_ok=True)
        elif not self.get("password") and not self.setup.exists():
            private_file(self.setup, secrets.token_hex(8).encode())
        self.preferences = Preferences.model_validate_json(self.get("preferences") or "{}")
        self.prune()

    def close(self):
        self.db.close()

    def encrypt(self, text: str) -> str:
        return self.cipher.encrypt(text.encode()).decode()

    def decrypt(self, text: str) -> str:
        return self.cipher.decrypt(text.encode()).decode()

    def get(self, key: str) -> str:
        with closing(self.db.execute("SELECT value FROM config WHERE name=?", (key,))) as cursor:
            row = cursor.fetchone()
        return row[0] if row else ""

    def set(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO config VALUES (?,?)", (key, value))

    def cookie(self, platform: str) -> str:
        value = self.get("cookie_" + platform)
        return self.decrypt(value) if value else ""

    def account(self, platform: str) -> str:
        # Keep pre-upgrade preferences until an explicit replacement or switch.
        saved = self.get("active_" + platform)
        if self.get("browser_" + platform) and saved != "cookie":
            return "browser"
        if self.get("cookie_" + platform):
            return self.get("kind_" + platform) or "manual"
        return "browser" if self.get("browser_" + platform) else ""

    def save_account(self, platform: str, kind: str, value: str = "") -> None:
        if kind in ("browser", "remove_browser"):
            keep = kind == "browser"
            values = {"browser_": "1" if keep else "", "active_": "browser" if keep else "cookie"}
        else:
            values = {"cookie_": self.encrypt(value) if value else "",
                      "kind_": kind if value else "", "active_": "cookie" if value else "browser"}
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO config VALUES (?,?)",
                                [(key + platform, val) for key, val in values.items()])

    def logged_in(self, session: str) -> bool:
        return bool(session and self.db.execute(
            "SELECT 1 FROM sessions WHERE token=? AND expires>?", (digest(session), time.time())
        ).fetchone())

    def prune(self) -> None:
        now = time.time()
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE expires<?", (now,))
            self.db.execute("UPDATE jobs SET source=NULL WHERE status='failed' AND updated<? AND source IS NOT NULL",
                            (now - 86400,))
            self.db.execute("DELETE FROM jobs WHERE status IN ('succeeded','failed','canceled') AND updated<?",
                            (now - self.preferences.retentionDays * 86400,))

    def job(self, job_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    def update(self, job_id: str, **fields) -> None:
        # Only internal keyword names are accepted, never a request dictionary.
        assignments = ",".join(f"{field}=?" for field in fields)
        with self.db:
            self.db.execute(f"UPDATE jobs SET {assignments},updated=? WHERE id=?",
                            (*fields.values(), time.time(), job_id))

    def insert(self, job_id: str, platform: str, link: str, source: str, folder: str) -> None:
        now = time.time()
        with self.db:
            self.db.execute("""INSERT INTO jobs(id,platform,link,source,folder,created,updated)
                               VALUES(?,?,?,?,?,?,?)""",
                            (job_id, platform, link, self.encrypt(source), folder, now, now))

    def tasks(self, status: str, platform: str, limit: int, offset: int, since: float) -> list[dict]:
        # Explicit fields: original share tokens, cookies and absolute paths never leave the server.
        rows = self.db.execute("""
            SELECT id,platform,link,status,progress,title,path,bytes,message,created,updated,folder
            FROM jobs WHERE (?='' OR status=?) AND (?='' OR platform=?) AND updated>=?
            ORDER BY created DESC, rowid DESC LIMIT ? OFFSET ?
        """, (status, status, platform, platform, since, limit, offset))
        return [dict(row) for row in rows]
