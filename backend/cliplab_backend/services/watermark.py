from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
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
    STTNInpaintError,
    STTNInpaintRuntime,
)
from cliplab_backend.schemas import WatermarkRegion
from cliplab_backend.services.download_utils import build_unique_mp4_path

MASK_EXPAND_PIXELS = 12
CHUNK_FRAME_COUNT = 80
TEMPORAL_BLEND_RADIUS = 2


def clamp_region(region: WatermarkRegion, width: int, height: int) -> tuple[int, int, int, int]:
    x1 = max(0, min(width - 1, int(region.x * width)))
    y1 = max(0, min(height - 1, int(region.y * height)))
    x2 = max(x1 + 1, min(width, int((region.x + region.width) * width)))
    y2 = max(y1 + 1, min(height, int((region.y + region.height) * height)))
    return x1, y1, x2, y2


def batch_generator[T](data: list[T], max_batch_size: int):
    size = max(1, max_batch_size)
    total = len(data)
    index = 0
    while index < total:
        yield data[index : index + size]
        index += size


def create_mask(
    size: tuple[int, int],
    coords_list: list[tuple[int, int, int, int]],
    expand_pixels: int = MASK_EXPAND_PIXELS,
) -> np.ndarray:
    mask = np.zeros(size, dtype=np.uint8)
    for xmin, xmax, ymin, ymax in coords_list:
        x1 = max(0, xmin - expand_pixels)
        y1 = max(0, ymin - expand_pixels)
        x2 = min(size[1], xmax + expand_pixels)
        y2 = min(size[0], ymax + expand_pixels)
        cv2.rectangle(mask, (x1, y1), (x2, y2), 255, thickness=-1)
    return mask


def _align_span(start: int, end: int, limit: int, multiple: int) -> tuple[int, int]:
    if multiple <= 1:
        return start, end
    length = end - start
    remainder = length % multiple
    if remainder == 0:
        return start, end
    padding = multiple - remainder
    left_padding = padding // 2
    right_padding = padding - left_padding
    start = max(0, start - left_padding)
    end = min(limit, end + right_padding)
    length = end - start
    remainder = length % multiple
    if remainder == 0:
        return start, end
    if end + (multiple - remainder) <= limit:
        end += multiple - remainder
    elif start - (multiple - remainder) >= 0:
        start -= multiple - remainder
    return start, end


def get_inpaint_areas_by_mask(
    width: int,
    height: int,
    preferred_height: int,
    mask: np.ndarray,
    multiple: int = 2,
) -> list[tuple[int, int, int, int]]:
    if mask.ndim == 3:
        binary_mask = (mask[:, :, 0] > 0).astype(np.uint8) * 255
    else:
        binary_mask = (mask > 0).astype(np.uint8) * 255

    if np.all(binary_mask == 0):
        return []

    num_labels, _labels, stats, centroids = cv2.connectedComponentsWithStats(binary_mask, connectivity=8)
    groups: list[list[dict[str, int]]] = []
    min_component_area = 16

    for label in range(1, num_labels):
        x = int(stats[label, cv2.CC_STAT_LEFT])
        y = int(stats[label, cv2.CC_STAT_TOP])
        component_width = int(stats[label, cv2.CC_STAT_WIDTH])
        component_height = int(stats[label, cv2.CC_STAT_HEIGHT])
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < min_component_area:
            continue

        component = {
            "x1": x,
            "x2": x + component_width,
            "y1": y,
            "y2": y + component_height,
            "center_y": int(centroids[label][1]),
        }

        merged = False
        for group in groups:
            group_x1 = min(item["x1"] for item in group)
            group_x2 = max(item["x2"] for item in group)
            group_y1 = min(item["y1"] for item in group)
            group_y2 = max(item["y2"] for item in group)
            candidate_y1 = min(group_y1, component["y1"])
            candidate_y2 = max(group_y2, component["y2"])
            x_gap = max(0, max(group_x1, component["x1"]) - min(group_x2, component["x2"]))
            y_gap = max(0, component["y1"] - group_y2, group_y1 - component["y2"])
            if candidate_y2 - candidate_y1 <= max(preferred_height, group_y2 - group_y1) and x_gap <= 48 and y_gap <= 24:
                group.append(component)
                merged = True
                break
        if not merged:
            groups.append([component])

    areas: list[tuple[int, int, int, int]] = []
    for group in groups:
        x1 = min(item["x1"] for item in group)
        x2 = max(item["x2"] for item in group)
        y1 = min(item["y1"] for item in group)
        y2 = max(item["y2"] for item in group)

        center_y = sum(item["center_y"] for item in group) // len(group)
        target_height = max(preferred_height, y2 - y1)
        ymin = max(0, center_y - target_height // 2)
        ymax = min(height, ymin + target_height)
        if ymax - ymin < target_height:
            ymin = max(0, ymax - target_height)

        xmin = max(0, x1 - MASK_EXPAND_PIXELS)
        xmax = min(width, x2 + MASK_EXPAND_PIXELS)
        ymin = max(0, ymin - MASK_EXPAND_PIXELS // 2)
        ymax = min(height, ymax + MASK_EXPAND_PIXELS // 2)

        ymin, ymax = _align_span(ymin, ymax, height, multiple)
        xmin, xmax = _align_span(xmin, xmax, width, multiple)
        area_tuple = (ymin, ymax, xmin, xmax)
        if area_tuple not in areas:
            areas.append(area_tuple)

    return areas


def build_watermark_output_path(input_path: str, output_directory: str) -> Path:
    source = Path(input_path)
    output_root = Path(output_directory).expanduser() if output_directory.strip() else source.parent
    return build_unique_mp4_path(output_root, f"{source.stem}_no_watermark")


@contextmanager
def _video_writer(path: Path, fps: float, size: tuple[int, int]) -> Iterator[Callable[[np.ndarray], None]]:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    if writer.isOpened():
        try:
            yield writer.write
        finally:
            writer.release()
        return

    # Some macOS OpenCV builds can decode MP4 but cannot open an mp4v writer.
    # Stream the same BGR frames to the bundled encoder, without buffering a second video.
    writer.release()
    width, height = size
    command = [
        settings.resolve_ffmpeg_path(), "-v", "error", "-y", "-f", "rawvideo",
        "-pix_fmt", "bgr24", "-video_size", f"{width}x{height}",
        "-framerate", str(Fraction(fps).limit_denominator(1001)), "-i", "pipe:0",
        "-an", "-c:v", "mpeg4", "-q:v", "3", "-pix_fmt", "yuv420p", str(path),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        assert encoder.stdin is not None
        stream = encoder.stdin

        def write(frame: np.ndarray) -> None:
            stream.write(np.ascontiguousarray(frame))

        yield write
    if encoder.returncode:
        raise ValueError(f"无法创建输出视频，FFmpeg 退出码 {encoder.returncode}。")


@dataclass(frozen=True)
class WatermarkProcessResult:
    output_path: str
    audio_merged: bool
    warning_message: str | None = None


class WatermarkService:
    def __init__(self) -> None:
        self.supported_algorithms = {"sttn_auto", "lama", "propainter"}
        self._sttn_runtime: STTNInpaintRuntime | None = None
        self._sttn_runtime_failed = False
        self._lama_runtime: LaMaInpaintRuntime | None = None
        self._lama_runtime_failed = False
        self._propainter_runtime: ProPainterInpaintRuntime | None = None
        self._propainter_runtime_failed = False

    def ensure_models(self, algorithm: str) -> None:
        if algorithm not in self.supported_algorithms:
            raise ValueError(f"Unsupported algorithm: {algorithm}")

    def process(
        self,
        input_path: str,
        output_directory: str,
        region: WatermarkRegion,
        algorithm: str,
        progress_callback: Callable[[int], None],
    ) -> WatermarkProcessResult:
        self.ensure_models(algorithm)
        source = Path(input_path)
        if not source.exists():
            raise FileNotFoundError(f"Input video does not exist: {input_path}")

        output_path = build_watermark_output_path(input_path, output_directory)

        capture = cv2.VideoCapture(str(source))
        if not capture.isOpened():
            raise ValueError("无法读取输入视频。")

        fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
        frame_count = max(1, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))

        selected = clamp_region(region, width, height)
        mask = create_mask((height, width), [(selected[0], selected[2], selected[1], selected[3])])
        preferred_height = max(selected[3] - selected[1] + MASK_EXPAND_PIXELS * 2, int(width * 3 / 16))
        inpaint_areas = get_inpaint_areas_by_mask(width, height, preferred_height, mask, multiple=2)
        if not inpaint_areas:
            inpaint_areas = [(selected[1], selected[3], selected[0], selected[2])]

        # AVFoundation expects a new file. Keep the working path private and
        # clean it up even if a frame, the encoder, or the audio merge fails.
        with tempfile.TemporaryDirectory(prefix="cliplab-video-") as directory:
            temp_path = Path(directory) / "silent.mp4"
            processed = 0
            try:
                with _video_writer(temp_path, fps, (width, height)) as write:
                    progress_callback(4)
                    while True:
                        chunk_frames = self._read_chunk(capture)
                        if not chunk_frames:
                            break
                        repaired_frames = self._repair_chunk(chunk_frames, inpaint_areas, mask, algorithm)
                        for frame in repaired_frames:
                            write(frame)
                            processed += 1
                            progress_callback(min(96, max(5, int(processed / frame_count * 100))))
            finally:
                capture.release()
            if not processed or not temp_path.is_file() or not temp_path.stat().st_size:
                raise ValueError("无法创建输出视频，未写入有效画面。")
            audio_result = self._merge_audio(source, temp_path, output_path)
            progress_callback(100)
            return audio_result

    def _read_chunk(self, capture: cv2.VideoCapture) -> list[np.ndarray]:
        frames: list[np.ndarray] = []
        for _ in range(CHUNK_FRAME_COUNT):
            ok, frame = capture.read()
            if not ok:
                break
            frames.append(frame)
        return frames

    def _repair_chunk(
        self,
        frames: list[np.ndarray],
        inpaint_areas: list[tuple[int, int, int, int]],
        mask: np.ndarray,
        algorithm: str,
    ) -> list[np.ndarray]:
        repaired_frames = [frame.copy() for frame in frames]
        for ymin, ymax, xmin, xmax in inpaint_areas:
            local_mask = mask[ymin:ymax, xmin:xmax]
            if np.count_nonzero(local_mask) == 0:
                continue
            crops = [frame[ymin:ymax, xmin:xmax].copy() for frame in repaired_frames]
            repaired_crops = self._run_region_inpaint(crops, local_mask, algorithm)
            alpha = self._build_blend_alpha(local_mask)
            for index, crop in enumerate(repaired_crops):
                target = repaired_frames[index][ymin:ymax, xmin:xmax].astype(np.float32)
                blended = crop.astype(np.float32) * alpha + target * (1.0 - alpha)
                repaired_frames[index][ymin:ymax, xmin:xmax] = np.clip(blended, 0, 255).astype(np.uint8)
        return repaired_frames

    def _run_region_inpaint(
        self,
        crops: list[np.ndarray],
        local_mask: np.ndarray,
        algorithm: str,
    ) -> list[np.ndarray]:
        if algorithm == "sttn_auto":
            sttn_runtime = self._get_sttn_runtime()
            if sttn_runtime is not None:
                return sttn_runtime.inpaint(crops, local_mask)

        if algorithm == "lama":
            lama_runtime = self._get_lama_runtime()
            if lama_runtime is not None:
                return lama_runtime.inpaint(crops, local_mask)

        if algorithm == "propainter":
            propainter_runtime = self._get_propainter_runtime()
            if propainter_runtime is not None:
                return propainter_runtime.inpaint(crops, local_mask)

        # Fallback to OpenCV if model not available
        radius = 5 if algorithm == "lama" else 3
        repaired = [cv2.inpaint(crop, local_mask, radius, cv2.INPAINT_TELEA) for crop in crops]
        if algorithm in ("sttn_auto", "propainter") and len(repaired) > 1:
            repaired = self._temporal_stabilize(repaired, local_mask)
        return repaired

    def _get_sttn_runtime(self) -> STTNInpaintRuntime | None:
        if self._sttn_runtime_failed:
            return None
        if self._sttn_runtime is not None:
            return self._sttn_runtime
        model_path = settings.models_dir / "sttn_auto.pth"
        try:
            self._sttn_runtime = STTNInpaintRuntime(model_path)
        except STTNInpaintError:
            self._sttn_runtime_failed = True
            self._sttn_runtime = None
        return self._sttn_runtime

    def _get_lama_runtime(self) -> LaMaInpaintRuntime | None:
        if self._lama_runtime_failed:
            return None
        if self._lama_runtime is not None:
            return self._lama_runtime
        model_path = settings.models_dir / "big-lama.pt"
        try:
            self._lama_runtime = LaMaInpaintRuntime(model_path)
        except LaMaInpaintError:
            self._lama_runtime_failed = True
            self._lama_runtime = None
        return self._lama_runtime

    def _get_propainter_runtime(self) -> ProPainterInpaintRuntime | None:
        if self._propainter_runtime_failed:
            return None
        if self._propainter_runtime is not None:
            return self._propainter_runtime
        try:
            self._propainter_runtime = ProPainterInpaintRuntime(settings.models_dir)
        except ProPainterError:
            self._propainter_runtime_failed = True
            self._propainter_runtime = None
        return self._propainter_runtime

    def _temporal_stabilize(self, crops: list[np.ndarray], local_mask: np.ndarray) -> list[np.ndarray]:
        mask_bool = local_mask > 0
        stabilized: list[np.ndarray] = []
        for index, crop in enumerate(crops):
            start = max(0, index - TEMPORAL_BLEND_RADIUS)
            end = min(len(crops), index + TEMPORAL_BLEND_RADIUS + 1)
            window = np.stack(crops[start:end]).astype(np.float32)
            temporal_reference = np.median(window, axis=0)
            current = crop.astype(np.float32)
            blended = current.copy()
            blended[mask_bool] = current[mask_bool] * 0.72 + temporal_reference[mask_bool] * 0.28
            stabilized.append(np.clip(blended, 0, 255).astype(np.uint8))
        return stabilized

    def _build_blend_alpha(self, local_mask: np.ndarray) -> np.ndarray:
        blurred = cv2.GaussianBlur(local_mask, (0, 0), sigmaX=2.4)
        alpha = (blurred.astype(np.float32) / 255.0)[:, :, None]
        return np.repeat(alpha, 3, axis=2)

    def _merge_audio(self, source: Path, video_without_audio: Path, output_path: Path) -> WatermarkProcessResult:
        command = [
            settings.resolve_ffmpeg_path(),
            "-y",
            "-i",
            str(video_without_audio),
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            "1:a?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(output_path),
        ]
        try:
            # FFmpeg prints UTF-8 paths even when the Windows system code page is GBK.
            completed = subprocess.run(command, check=False, capture_output=True)
        except (OSError, subprocess.SubprocessError) as error:
            shutil.copy2(video_without_audio, output_path)
            return WatermarkProcessResult(
                output_path=str(output_path),
                audio_merged=False,
                warning_message=f"音轨合并失败，已输出静音视频：{error}",
            )

        if completed.returncode == 0:
            return WatermarkProcessResult(output_path=str(output_path), audio_merged=True, warning_message=None)

        shutil.copy2(video_without_audio, output_path)
        stderr = (completed.stderr or completed.stdout or b"").decode("utf-8", errors="replace").strip()
        detail = stderr or f"ffmpeg exited with code {completed.returncode}"
        return WatermarkProcessResult(
            output_path=str(output_path),
            audio_merged=False,
            warning_message=f"音轨合并失败，已输出静音视频：{detail}",
        )
