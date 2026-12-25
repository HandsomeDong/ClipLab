"""Exercise the distribution as built, without using the developer's profile or port."""
from contextlib import contextmanager
import errno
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
from urllib.request import build_opener, ProxyHandler, Request
from zipfile import ZipFile

from imageio_ffmpeg import get_ffmpeg_exe


ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
PREFIX = ROOT / "release" / f"ClipLab-{VERSION}"


def check_desktop_files(archive):
    # ASAR headers contain a length-prefixed JSON directory tree.
    prefix = archive.read(16)
    size = int.from_bytes(prefix[12:16], "little")
    files = json.loads(archive.read(size))["files"]
    for relative in (
        "dist/index.html", "dist/remote.html", "dist/login.html",
        "dist-electron/electron/main.js", "dist-electron/electron/preload.cjs",
        "dist-electron/electron/login-preload.cjs", "dist-electron/electron/login-window.js",
        "dist-electron/electron/platform-login.js", "dist-electron/electron/downloads.js",
    ):
        entry = {"files": files}
        for part in relative.split("/"):
            entry = entry["files"][part]
        if not entry["size"]:
            raise RuntimeError(f"Empty application file: {relative}")

    def check_names(entries):
        for name, entry in entries.items():
            if name.lower() in {"cookies", "cliplab.sqlite3", "douyin.bin", "kuaishou.bin", "local state"}:
                raise RuntimeError(f"User data in application archive: {name}")
            if "files" in entry:
                check_names(entry["files"])

    check_names(files)


def detach_test_image(mount: Path):
    # macOS can hold the application open briefly after its backend has exited.
    # Only retry a busy volume. Other failures must still fail the job.
    for delay in (0.5, 1, 2, 4):
        result = subprocess.run(["hdiutil", "detach", mount])
        if result.returncode != errno.EBUSY:
            result.check_returncode()
            return
        time.sleep(delay)
    # This is our private, read-only DMG mount, never a user-selected disk.
    subprocess.run(["hdiutil", "detach", mount, "-force"], check=True)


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
            with package.open("resources/app.asar") as archive:
                check_desktop_files(archive)
            for name in package.namelist():
                if name.startswith("resources/backend/dist/"):
                    package.extract(name, work)
            yield work / backend
    elif sys.platform == "darwin":
        image = f"{PREFIX}-macOS-{arch}.dmg"
        mount = work / "volume"
        subprocess.run(["hdiutil", "verify", image], check=True)
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image], check=True)
        try:
            app = mount / "ClipLab.app"
            subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
            resources = app / "Contents/Resources"
            with (resources / "app.asar").open("rb") as archive:
                check_desktop_files(archive)
            backend = resources / "backend/dist/cliplab-backend"
            for binary in (app / "Contents/MacOS/ClipLab", backend):
                subprocess.run(["lipo", binary, "-verify_arch", "x86_64" if arch == "x64" else arch], check=True)
            yield backend
        finally:
            detach_test_image(mount)
    else:
        raise RuntimeError(f"Unsupported host: {sys.platform}")


def check_video(client, url: str, work: Path):
    # Generate a tiny local fixture with an audio track, then require both streams
    # to decode after the bundled backend has processed a real queued task.
    source = work / "测试 片段.mp4"
    ffmpeg = get_ffmpeg_exe()
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "0.5",
        "-c:v", "mpeg4", "-c:a", "aac", str(source),
    ], check=True, timeout=30)
    request = Request(url + "/api/tasks/remove-watermark", json.dumps({
        "inputPath": str(source),
        "outputDirectory": str(work),
        "region": {"x": 0.3, "y": 0.7, "width": 0.2, "height": 0.1},
        "algorithm": "sttn_auto",
    }).encode(), {"Content-Type": "application/json"})
    with client.open(request, timeout=10) as response:
        task = json.load(response)
    deadline = time.monotonic() + 45
    while task["status"] in {"queued", "running"}:
        if time.monotonic() > deadline:
            raise TimeoutError("Packaged video task stalled")
        time.sleep(0.3)
        with client.open(f"{url}/api/tasks/{task['id']}", timeout=5) as response:
            task = json.load(response)
    if task["status"] != "succeeded" or not task["metadata"].get("audioMerged"):
        raise RuntimeError(f"Packaged video task failed: {task}")
    subprocess.run([
        ffmpeg, "-v", "error", "-xerror", "-i", task["outputPath"],
        "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-",
    ], check=True, timeout=30)
    print("Verified video and audio from a packaged watermark task")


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
        # A system FFmpeg on the runner must not mask a missing bundled binary.
        "PATH": str(Path(os.environ["SystemRoot"]) / "System32") if sys.platform == "win32" else "/usr/bin:/bin",
        "CLIPLAB_FFMPEG_PATH": "ffmpeg",
        "IMAGEIO_FFMPEG_EXE": "",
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
        check_video(client, url, work)
    finally:
        if backend.poll() is None:
            # Ask Uvicorn to shut down cleanly before releasing the temporary profile.
            if sys.platform == "win32":
                try:
                    backend.send_signal(signal.CTRL_BREAK_EVENT)
                    backend.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    if backend.poll() is None:
                        backend.kill()
            else:
                backend.terminate()
            backend.wait(timeout=20)


if __name__ == "__main__":
    target = sys.argv[1]
    machine = platform.machine().lower()
    if {"amd64": "x64", "x86_64": "x64", "arm64": "arm64"}.get(machine) != target:
        raise RuntimeError(f"Expected {target}, Python is running on {machine}")
    temp = TemporaryDirectory(prefix="cliplab-")
    try:
        directory = Path(temp.name)
        with embedded_backend(target, directory) as executable:
            check_backend(executable, directory)
    finally:
        # On Windows the extracted FFmpeg executable can briefly remain locked
        # after the subprocess exits. Retry cleanup only, never the test itself.
        for attempt in range(6):
            try:
                temp.cleanup()
                break
            except PermissionError:
                if sys.platform != "win32" or attempt == 5:
                    raise
                time.sleep(0.2 * 2**attempt)
    print(f"Verified ClipLab {VERSION} and its packaged backend on {platform.platform()}")
