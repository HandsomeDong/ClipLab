"""Stream just the model strip across the FFmpeg boundary, never the full video."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import math
from pathlib import Path
import subprocess
import tempfile
from typing import BinaryIO

import numpy as np

from cliplab_backend.config import settings
from .detail import DetailRecovery, Patch
from .subtitle import HEIGHT, WIDTH, SubtitleModel, predictions, subtitle_alpha
from .temporal import Rect
from .timing import FrameTiming

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class Band:
    width: int
    height: int
    top: int
    selection: Rect

    @classmethod
    def for_selection(cls, size: tuple[int, int], rect: Rect) -> Band:
        width, height = size
        x, y, right, bottom = rect
        # Round inward for 4:2:0 chroma, so even the last column stays in the box.
        x, y = x + x % 2, y + y % 2
        right, bottom = right - right % 2, bottom - bottom % 2
        if right - x < 8 or bottom - y < 4:
            raise ValueError("字幕选区过小，请框住完整的一行字幕和描边。")
        preferred = max(width * HEIGHT // WIDTH, bottom - y + 8)
        band_height = min(height, preferred + preferred % 2)
        top = min(height - band_height, max(0, (y + bottom - band_height) // 2))
        return cls(width, band_height, top - top % 2, (x, y, right, bottom))

    @property
    def model_rect(self) -> Rect:
        x, y, right, bottom = self.selection
        return (x * WIDTH // self.width, (y - self.top) * HEIGHT // self.height,
                math.ceil(right * WIDTH / self.width), math.ceil((bottom - self.top) * HEIGHT / self.height))

    def reader(self) -> str:
        return f"crop={self.width}:{self.height}:0:{self.top}:exact=1,scale={WIDTH}:{HEIGHT}:flags=bicubic"

    def overlay(self, fps: Fraction, timing: FrameTiming | None) -> str:
        x, y, right, bottom = self.selection
        filters = (f"scale={self.width}:{self.height}:flags=bilinear,format=yuva420p,"
                   f"crop={right - x}:{bottom - y}:{x}:{y - self.top}:exact=1,")
        if timing:
            return timing.overlay(filters, x, y)
        # Pair by decoded frame number for constant-rate video.
        clock = f"settb={fps.denominator}/{fps.numerator},setpts=N"
        return (
            f"[1:v]{filters}{clock}[patch];"
            f"[0:v:0]{clock}[base];"
            f"[base][patch]overlay={x}:{y}:eof_action=pass:repeatlast=0[out]"
        )


@lru_cache(maxsize=12)
def _encoder(ffmpeg: str, width: int, height: int) -> tuple[str, ...]:
    if width % 2 or height % 2:
        return "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv444p"
    nvenc = ("-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-rc", "vbr",
             "-cq", "20", "-b:v", "0", "-pix_fmt", "yuv420p")
    # Merely listing h264_nvenc doesn't imply that a matching GPU/driver exists.
    try:
        probe = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"color=size={width}x{height}",
             "-frames:v", "1", *nvenc, "-f", "null", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, creationflags=HIDDEN,
        )
        if probe.returncode == 0:
            return nvenc
    except (subprocess.SubprocessError, OSError):
        pass
    return "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p"


@contextmanager
def _pipe(command: list[str], decode: bool, cwd: Path | None = None) -> Iterator[BinaryIO]:
    # A temporary error stream avoids deadlocks on verbose decoder failures.
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL if decode else subprocess.PIPE,
                stdout=subprocess.PIPE if decode else subprocess.DEVNULL, stderr=errors, creationflags=HIDDEN, cwd=cwd,
            )
        except OSError as exc:
            raise ValueError("无法启动 FFmpeg，请检查程序文件是否完整。") from exc
        stream = process.stdout if decode else process.stdin
        assert stream is not None
        try:
            try:
                with stream:
                    yield stream
            except BrokenPipeError:
                pass
            code = process.wait()
            if code:
                errors.seek(0)
                detail = errors.read(400).decode("utf-8", "replace").strip()
                stage = "解码" if decode else "编码"
                raise ValueError(f"视频{stage}失败（FFmpeg {code}）。{detail}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def _strips(stream: BinaryIO) -> Iterator[np.ndarray]:
    frame_bytes = WIDTH * HEIGHT * 3
    while data := stream.read(frame_bytes):
        if len(data) != frame_bytes:
            raise ValueError("字幕画面解码中断，未生成输出文件。")
        yield np.frombuffer(data, np.uint8).reshape(HEIGHT, WIDTH, 3)


def process_subtitles(
    model: SubtitleModel, source: Path, target: Path, size: tuple[int, int], fps: float,
    total: int, selection: Rect, detect: bool, progress: Callable[[int], None], timing: FrameTiming | None = None,
) -> tuple[int, int, str]:
    band = Band.for_selection(size, selection)
    rect = band.model_rect
    rate = Fraction(fps).limit_denominator(1001)
    ffmpeg = settings.resolve_ffmpeg_path()
    codec = _encoder(ffmpeg, *size)
    # Partial masks are computed in model space. The original picture stays
    # in FFmpeg at native resolution and bypasses the model outside the mask.
    base = [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-y", "-threads", "6", "-i", str(source.resolve())]
    decode = base + [
        "-map", "0:v:0", "-filter_threads", "2", "-vf", band.reader(), "-an", "-threads", "1",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    encode = base + [
        "-thread_queue_size", "16", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{WIDTH}x{HEIGHT}",
        "-framerate", str(rate), "-i", "pipe:0", "-filter_complex_threads", "4",
        "-filter_complex", band.overlay(rate, timing), "-map", "[out]", "-an", "-map_metadata", "-1",
        *(timing.encoder_flags() if timing else ["-r", str(rate)]), *codec, str(target.resolve()),
    ]
    count = changed = last_progress = 0
    rgba = np.empty((HEIGHT, WIDTH, 4), np.uint8)
    full = np.full((HEIGHT, WIDTH), 255, np.uint8)

    def patches(reader: BinaryIO) -> Iterator[Patch]:
        for index, (original, estimate) in enumerate(predictions(model, _strips(reader))):
            alpha = subtitle_alpha(original, estimate, rect) if detect else full
            yield Patch(index, original, estimate, alpha)

    with _pipe(decode, True) as reader, _pipe(encode, False, target.parent if timing else None) as writer:
        frames = patches(reader)
        if detect:
            frames = DetailRecovery(fps).apply(frames)
        for patch in frames:
            rgba[:, :, :3] = patch.estimate
            rgba[:, :, 3] = patch.alpha
            changed += int(patch.alpha.any())
            writer.write(rgba)
            count += 1
            value = min(96, max(5, int(count / total * 96)))
            if value > last_progress:
                progress(value)
                last_progress = value
    if not count:
        raise ValueError("没有读取到可处理的视频帧。")
    return count, changed, codec[1]
