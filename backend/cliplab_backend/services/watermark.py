from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from fractions import Fraction
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Iterator

import cv2
import numpy as np

from cliplab_backend.config import settings
from cliplab_backend.inpaint import (
    LaMaInpaintError,
    LaMaInpaintRuntime,
    ProPainterError,
    ProPainterInpaintRuntime,
)
from cliplab_backend.inpaint.subtitle import SubtitleModel, load_subtitle_model, torch_weights, verified_graph
from cliplab_backend.inpaint.subtitle_video import process_subtitles
from cliplab_backend.inpaint.temporal import Rect, context_rect, restore_frame, shots, text_masks
from cliplab_backend.inpaint.timing import FrameTiming, variable_timing
from cliplab_backend.schemas import WatermarkRegion
from cliplab_backend.services.download_utils import build_unique_mp4_path

MAX_BATCH_FRAMES = 28
FRAME_BUDGET = 144 * 1024 * 1024


def clamp_region(region: WatermarkRegion, width: int, height: int) -> tuple[int, int, int, int]:
    x1 = max(0, min(width - 1, int(region.x * width)))
    y1 = max(0, min(height - 1, int(region.y * height)))
    x2 = max(x1 + 1, min(width, math.ceil((region.x + region.width) * width - 1e-8)))
    y2 = max(y1 + 1, min(height, math.ceil((region.y + region.height) * height - 1e-8)))
    return x1, y1, x2, y2


def build_watermark_output_path(input_path: str, output_directory: str) -> Path:
    source = Path(input_path)
    output_root = Path(output_directory).expanduser() if output_directory.strip() else source.parent
    return build_unique_mp4_path(output_root, f"{source.stem}_no_watermark")


@contextmanager
def _video_writer(
    path: Path, fps: float, size: tuple[int, int], timing: FrameTiming | None = None,
) -> Iterator[Callable[[np.ndarray], None]]:
    """Prefer the bundled H.264 encoder. OpenCV's mp4v often fails in desktop players."""
    width, height = size
    pixel_format = "yuv420p" if width % 2 == height % 2 == 0 else "yuv444p"
    command = [
        settings.resolve_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
        *(["-i", str(timing.source)] if timing else []),
        "-f", "rawvideo",
        "-pix_fmt", "bgr24", "-video_size", f"{width}x{height}",
        "-framerate", str(Fraction(fps).limit_denominator(1001)), "-i", "pipe:0",
        *(["-filter_complex", timing.overlay(), "-map", "[out]", *timing.encoder_flags()] if timing else []),
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
        "-pix_fmt", pixel_format, "-movflags", "+faststart", str(path.resolve()),
    ]
    try:
        encoder = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   cwd=path.parent if timing else None,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        # Development installations may lack FFmpeg. Never truncate an odd dimension.
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
        try:
            if not writer.isOpened() or pixel_format != "yuv420p":
                raise ValueError("无法创建输出视频，请确认 FFmpeg 可用。")
            yield writer.write
        finally:
            writer.release()
        return

    try:
        with encoder:
            assert encoder.stdin is not None
            stream = encoder.stdin

            def write(frame: np.ndarray) -> None:
                stream.write(np.ascontiguousarray(frame))

            yield write
    except BrokenPipeError:
        raise ValueError("视频编码中断，请检查保存目录的剩余空间。") from None
    if encoder.returncode:
        raise ValueError(f"无法创建输出视频，FFmpeg 退出码 {encoder.returncode}。")


@dataclass(frozen=True)
class WatermarkProcessResult:
    output_path: str
    audio_merged: bool
    warning_message: str | None = None
    engine: str | None = None
    encoder: str | None = None
    repaired_frames: int = 0
    total_frames: int = 0


class WatermarkService:
    def __init__(self) -> None:
        self.supported_algorithms = {"sttn_auto", "lama", "propainter"}
        self._loaded: dict[str, object] = {}
        self._subtitles: SubtitleModel | None = None

    def ensure_models(self, algorithm: str) -> None:
        if algorithm not in self.supported_algorithms:
            raise ValueError(f"Unsupported algorithm: {algorithm}")

    def _runtime(self, algorithm: str):
        if algorithm == "sttn_auto":
            return None
        if algorithm in self._loaded:
            return self._loaded[algorithm]
        try:
            if algorithm == "lama":
                runtime = LaMaInpaintRuntime(settings.models_dir / "big-lama.pt")
            else:
                runtime = ProPainterInpaintRuntime(settings.models_dir)
        except (LaMaInpaintError, ProPainterError, ImportError, OSError, RuntimeError):
            return None
        self._loaded[algorithm] = runtime
        return runtime

    def process(
        self,
        input_path: str,
        output_directory: str,
        region: WatermarkRegion,
        algorithm: str,
        progress_callback: Callable[[int], None],
        mask_mode: str = "auto",
    ) -> WatermarkProcessResult:
        self.ensure_models(algorithm)
        if mask_mode == "auto":
            ai = algorithm == "sttn_auto" and (verified_graph() or torch_weights())
            mask_mode = "subtitle" if ai else "smart"
        if mask_mode not in {"smart", "box", "subtitle", "subtitle_all"}:
            raise ValueError("不支持的水印处理方式。")
        source = Path(input_path)
        if not source.is_file():
            raise FileNotFoundError(f"找不到源视频：{input_path}")
        if region.x >= 1 or region.y >= 1 or region.width <= 0 or region.height <= 0:
            raise ValueError("水印区域为空，请重新框选。")
        output_path = build_watermark_output_path(input_path, output_directory)
        capture = cv2.VideoCapture(str(source))
        try:
            if not capture.isOpened():
                raise ValueError("无法读取输入视频。")
            capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
            ok, first = capture.read()
            if not ok:
                raise ValueError("视频中没有可解码的画面。")
            # Use the decoded frame, including phone rotation, just as the preview does.
            height, width = first.shape[:2]
            fps = capture.get(cv2.CAP_PROP_FPS)
            if not math.isfinite(fps) or fps <= 0:
                fps = 30.
            total = max(1, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
            region_px = clamp_region(region, width, height)
            x, y, right, bottom = region_px
            if mask_mode == "box" and region_px == (0, 0, width, height):
                raise ValueError("整框修复需要保留周围背景，请缩小水印选区。")
            context = context_rect(region_px, width, height)
            l, t, _, _ = context
            rect = x - l, y - t, right - l, bottom - t
            encoder = None
            with tempfile.TemporaryDirectory(prefix=".cliplab-video-", dir=output_path.parent) as directory:
                silent = Path(directory) / "silent.mp4"
                merged = Path(directory) / "merged.mp4"
                progress_callback(4)
                timing = variable_timing(source, silent.parent, fps)
                if timing:
                    total = timing.frames
                if mask_mode in {"subtitle", "subtitle_all"}:
                    # Keep only the metadata probe in OpenCV. The full frame
                    # stays in FFmpeg while the model processes a narrow band.
                    capture.release()
                    self._subtitles = self._subtitles or load_subtitle_model()
                    engine = self._subtitles.engine
                    count, changed, encoder = process_subtitles(
                        self._subtitles, source, silent, (width, height), fps, total, region_px,
                        mask_mode == "subtitle", progress_callback, timing,
                    )
                else:
                    runtime = self._runtime(algorithm)
                    engine = algorithm if runtime is not None else "opencv_motion"
                    with _video_writer(silent, fps, (width, height), timing) as write:
                        count, changed = self._process_frames(
                            capture, first, context, rect, mask_mode, runtime, write, total, progress_callback
                        )
                if not silent.is_file() or not silent.stat().st_size:
                    raise ValueError("无法创建输出视频，未写入有效画面。")
                if timing and count != timing.frames:
                    raise ValueError("变帧率视频的帧数和时间戳不一致，请检查源文件是否完整。")
                progress_callback(97)
                duration = timing.duration if timing else count / fps
                result = self._merge_audio(source, silent, merged, duration=duration)
                if output_path.exists():
                    output_path = build_watermark_output_path(input_path, output_directory)
                merged.rename(output_path)
                warnings = []
                if not changed:
                    if mask_mode == "subtitle":
                        warnings.append("未检测到明显字幕。可检查选区或关闭“仅修复有字幕的画面”后重试。")
                    else:
                        warnings.append("未检测到明显的文字水印，画面已保留。处理小图标时可改用整框修复。")
                if engine == "opencv_motion" and algorithm != "sttn_auto":
                    warnings.append("所选模型不可用，已使用内置运动补偿修复。")
                if engine == "sttn_cpu":
                    warnings.append("本次 STTN 使用 CPU 推理，处理时间较长。")
                if result.warning_message:
                    warnings.append(result.warning_message)
                progress_callback(100)
                return replace(result, output_path=str(output_path), engine=engine, encoder=encoder, repaired_frames=changed,
                               total_frames=count, warning_message=" ".join(warnings) or None)
        finally:
            capture.release()

    def _process_frames(
        self, capture, first: np.ndarray, context: Rect, rect: Rect, mode: str, runtime,
        write: Callable[[np.ndarray], None], total: int, progress: Callable[[int], None],
    ) -> tuple[int, int]:
        l, t, r, b = context
        x, y, right, bottom = rect
        # Bound full-resolution memory. Only small untouched crops cross a
        # batch boundary; the overlap supplies past and future references.
        cost = first.nbytes + (r - l) * (b - t) * 8
        capacity = min(MAX_BATCH_FRAMES, max(3, FRAME_BUDGET // cost))
        overlap = min(6, capacity // 3)
        pending = [first]
        history: list[np.ndarray] = []
        finished = False
        processed = changed = last_progress = 0
        while pending:
            while len(pending) < capacity:
                ok, frame = capture.read()
                if not ok:
                    finished = True
                    break
                if frame.shape != first.shape:
                    raise ValueError("视频分辨率发生变化，无法直接修复。")
                pending.append(frame)
            output_count = len(pending) if finished else len(pending) - overlap
            crops = history + [img[t:b, l:r].copy() for img in pending]
            grays = [cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) for crop in crops]
            start, stop = len(history), len(history) + output_count
            for shot in shots(grays, rect):
                if shot.stop <= start or shot.start >= stop:
                    continue
                frames = crops[shot.start:shot.stop]
                if mode == "smart":
                    masks = text_masks(grays[shot.start:shot.stop], rect)
                else:
                    box = np.zeros_like(grays[0])
                    box[y:bottom, x:right] = 255
                    masks = [box] * len(frames)
                predictions = None
                if runtime is not None:
                    union = np.bitwise_or.reduce(masks)
                    if cv2.countNonZero(union):
                        predictions = runtime.inpaint(frames, union)
                for i in range(max(start, shot.start), min(stop, shot.stop)):
                    idx = i - shot.start
                    full = pending[i - start]
                    mask = masks[idx]
                    if cv2.countNonZero(mask):
                        repaired = (predictions[idx] if predictions is not None else
                                    restore_frame(frames, masks, shot.positions, idx, rect))
                        # Exact clipping. Never blend the original lettering
                        # back into the repair or replace unselected texture.
                        cv2.copyTo(repaired, mask, full[t:b, l:r])
                        changed += 1
                    write(full)
                    processed += 1
                    value = min(96, max(5, int(processed / total * 96)))
                    if value > last_progress:
                        progress(value)
                        last_progress = value
            history = crops[max(0, stop - overlap):stop]
            pending = pending[output_count:]
        return processed, changed

    def _merge_audio(self, source: Path, video_without_audio: Path, output_path: Path,
                     duration: float | None = None) -> WatermarkProcessResult:
        command = [
            settings.resolve_ffmpeg_path(), "-nostdin", "-v", "error", "-y",
            "-i", str(video_without_audio), "-i", str(source), "-map", "0:v:0", "-map", "1:a?",
            "-map_metadata", "-1", "-map_chapters", "-1", "-c:v", "copy", "-movflags", "+faststart",
        ]
        # Limit a longer soundtrack to the video, never truncate video to a shorter soundtrack.
        if duration is not None:
            command.extend(["-t", f"{duration:.9f}"])
        for codec in ("copy", "aac"):
            try:
                completed = subprocess.run(command + ["-c:a", codec, str(output_path)],
                                           check=False, capture_output=True)
            except (OSError, subprocess.SubprocessError) as error:
                detail = str(error)
                break
            if completed.returncode == 0:
                return WatermarkProcessResult(output_path=str(output_path), audio_merged=True)
            detail = (completed.stderr or completed.stdout or b"").decode("utf-8", errors="replace").strip()
            detail = detail or f"FFmpeg 退出码 {completed.returncode}"
        shutil.copy2(video_without_audio, output_path)
        return WatermarkProcessResult(
            output_path=str(output_path), audio_merged=False,
            warning_message=f"音轨合并失败，已输出静音视频：{detail[:320]}",
        )
