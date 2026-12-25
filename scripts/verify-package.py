"""Exercise the distribution as built, without using the developer's profile or port."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import build_opener, ProxyHandler
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
PREFIX = ROOT / "release" / f"ClipLab-{VERSION}"


@contextmanager
def embedded_backend(arch: str, work: Path):
    if sys.platform == "win32":
        installer = Path(f"{PREFIX}-Windows-{arch}-Setup.exe")
        with installer.open("rb") as handle:
            if handle.read(2) != b"MZ":
                raise RuntimeError(f"Not a Windows installer: {installer}")
        with ZipFile(f"{PREFIX}-Windows-{arch}.zip") as package:
            backend = "resources/backend/dist/cliplab-backend.exe"
            for name in ("ClipLab.exe", "resources/app.asar", "Allow-ClipLab-LAN.cmd", backend):
                if not package.getinfo(name).file_size:
                    raise RuntimeError(f"Empty file in portable package: {name}")
            if bad_file := package.testzip():
                raise RuntimeError(f"Invalid ZIP entry: {bad_file}")
            yield Path(package.extract(backend, work))
    elif sys.platform == "darwin":
        image = f"{PREFIX}-macOS-{arch}.dmg"
        mount = work / "volume"
        subprocess.run(["hdiutil", "verify", image], check=True)
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image], check=True)
        try:
            app = mount / "ClipLab.app"
            subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
            resources = app / "Contents/Resources"
            (resources / "app.asar").stat()
            backend = resources / "backend/dist/cliplab-backend"
            for binary in (app / "Contents/MacOS/ClipLab", backend):
                subprocess.run(["lipo", binary, "-verify_arch", "x86_64" if arch == "x64" else arch], check=True)
            yield backend
        finally:
            subprocess.run(["hdiutil", "detach", mount], check=True)
    else:
        raise RuntimeError(f"Unsupported host: {sys.platform}")


def check_backend(binary: Path, work: Path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "CLIPLAB_APP_DATA": str(work / "profile"),
        "CLIPLAB_PID_FILE": str(work / "backend.pid"),
        "CLIPLAB_HOST": "127.0.0.1",
        "CLIPLAB_PORT": str(port),
        "CLIPLAB_BACKEND_URL": url,
    }
    client = build_opener(ProxyHandler({}))
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    backend = subprocess.Popen([binary], cwd=work, env=env, creationflags=flags)
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if backend.poll() is not None:
                raise RuntimeError(f"Backend exited early ({backend.returncode})")
            if (work / "backend.pid").exists():
                try:
                    with client.open(url + "/api/health", timeout=2) as response:
                        if json.load(response).get("status") == "ok":
                            break
                except OSError:
                    pass
            time.sleep(0.5)
        else:
            raise TimeoutError("Packaged backend did not become ready")
        with client.open(url + "/api/tasks", timeout=5) as response:
            if json.load(response) != []:
                raise RuntimeError("Unexpected task response from fresh profile")
    finally:
        if backend.poll() is None:
            # Let the PyInstaller parent clean up once its server child exits.
            if sys.platform == "win32":
                try:
                    backend.send_signal(signal.CTRL_BREAK_EVENT)
                    backend.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    if backend.poll() is None:
                        subprocess.run(["taskkill", "/PID", str(backend.pid), "/T", "/F"], check=True)
            else:
                backend.terminate()
            backend.wait(timeout=20)
        if sys.platform == "win32":
            # Windows can keep the executable mapped briefly after process exit.
            for attempt in range(50):
                try:
                    binary.unlink()
                    break
                except PermissionError:
                    if attempt == 49:
                        raise
                    time.sleep(0.1)


if __name__ == "__main__":
    target = sys.argv[1]
    machine = platform.machine().lower()
    if {"amd64": "x64", "x86_64": "x64", "arm64": "arm64"}.get(machine) != target:
        raise RuntimeError(f"Expected {target}, Python is running on {machine}")
    with TemporaryDirectory(prefix="cliplab-") as temp:
        directory = Path(temp)
        with embedded_backend(target, directory) as executable:
            check_backend(executable, directory)
    print(f"Verified ClipLab {VERSION} and its packaged backend on {platform.platform()}")
