"""STTN inference and selective subtitle compositing on small RGB strips."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from functools import lru_cache
import hashlib
import importlib.util
from pathlib import Path
import sys
from typing import Protocol

import cv2
import numpy as np

from cliplab_backend.config import settings
from .sttn import STTNInpaintError, STTNInpaintRuntime
from .temporal import Rect

WIDTH, HEIGHT, BATCH = 640, 120, 6
GRAPH_SHA256 = "61ae03e2b27569ff24f4d436fcf6ff528106bb9c581899ad1568b6a10c57ba62"


class SubtitleModel(Protocol):
    engine: str

    def predict(self, frames: np.ndarray) -> np.ndarray: ...


def graph_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "models" / "sttn.onnx"
    return Path(__file__).resolve().parents[2] / "build" / "sttn" / "sttn.onnx"


@lru_cache(maxsize=2)
def _matches_graph(path: Path, size: int, mtime: int) -> bool:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == GRAPH_SHA256


def verified_graph() -> Path | None:
    path = graph_path()
    try:
        info = path.stat()
        if _matches_graph(path, info.st_size, info.st_mtime_ns) and importlib.util.find_spec("onnxruntime"):
            return path
    except (OSError, ImportError):
        pass
    return None


def torch_weights() -> Path | None:
    path = settings.models_dir / "sttn_auto.pth"
    if path.is_file() and path.stat().st_size and importlib.util.find_spec("torch"):
        return path
    return None


class OnnxSTTN:
    """The packaged graph accepts and returns NHWC uint8 RGB, including normalization."""

    def __init__(self, path: Path) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.intra_op_num_threads = 4
        providers = ["CPUExecutionProvider"]
        if "DmlExecutionProvider" in ort.get_available_providers():
            providers.insert(0, "DmlExecutionProvider")
        self.session = ort.InferenceSession(str(path), sess_options=options, providers=providers)
        self.session.disable_fallback()
        self.engine = "sttn_directml" if "DmlExecutionProvider" in self.session.get_providers() else "sttn_cpu"

    def predict(self, frames: np.ndarray) -> np.ndarray:
        return self.session.run(None, {"frames": frames})[0]


def load_subtitle_model() -> SubtitleModel:
    graph = verified_graph()
    if graph:
        try:
            return OnnxSTTN(graph)
        except Exception as exc:
            raise STTNInpaintError("STTN 启动失败，请检查显卡驱动或改用文字水印模式。") from exc
    if path := torch_weights():
        return STTNInpaintRuntime(path)
    raise STTNInpaintError("未找到可用的 STTN 模型或运行环境。请检查模型管理，或改用文字水印模式。")


def subtitle_alpha(source: np.ndarray, repaired: np.ndarray, rect: Rect) -> np.ndarray:
    """Require a dense group of changed strokes, not merely a change in texture.

    All thresholds and stroke widths refer to the 640 x 120 model grid.
    The final crop in the encoder enforces the user's original pixel bounds.
    """
    x, y, right, bottom = rect
    alpha = np.zeros((HEIGHT, WIDTH), np.uint8)
    area = np.s_[y:bottom, x:right]
    gray = cv2.cvtColor(source[area], cv2.COLOR_RGB2GRAY)
    estimate = cv2.cvtColor(repaired[area], cv2.COLOR_RGB2GRAY)
    error = cv2.absdiff(gray, estimate)
    contrast = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8))
    strokes = ((contrast > 140) & (error > 60)).astype(np.uint8)
    density = cv2.boxFilter(strokes, cv2.CV_16U, (13, 13), normalize=False, borderType=cv2.BORDER_CONSTANT)
    strong = density >= 90
    # Thin letters occupy fewer pixels. Look for a word-length run where
    # the estimate removes fine edges and exposes an even background.
    smooth = cv2.morphologyEx(estimate, cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8))
    fine = ((contrast > 70) & (error > 32) & (smooth <= 12)).astype(np.uint8)
    word = cv2.boxFilter(fine, cv2.CV_16U, (39, 11), normalize=False, borderType=cv2.BORDER_CONSTANT)
    strong |= word >= 150
    if np.count_nonzero(strong) < 6:
        return alpha
    # Nearby punctuation and outlines may be faint. Keep them with the word
    # but reject disconnected changes to hands, clothing and scenery.
    weak = ((density >= 22) | (word >= 45)).astype(np.uint8)
    connected = cv2.morphologyEx(weak, cv2.MORPH_CLOSE, np.ones((5, 15), np.uint8))
    count, labels = cv2.connectedComponents(connected)
    keep = np.zeros(count, np.uint8)
    keep[labels[strong]] = 255
    keep[0] = 0
    core = keep[labels]
    if cv2.countNonZero(core) < 230:
        return alpha
    mask = cv2.dilate(core, np.ones((7, 7), np.uint8))
    alpha[area] = cv2.GaussianBlur(mask, (7, 7), 1.2)
    return alpha


def _predict(model: SubtitleModel, frames: list[np.ndarray]) -> np.ndarray:
    # The last window of a scene is padded from that same scene. No pixels
    # from the following camera angle may contribute to a restored subtitle.
    batch = np.stack(frames + [frames[-1]] * (BATCH - len(frames)))
    try:
        return model.predict(batch)[:len(frames)]
    except Exception as exc:
        raise STTNInpaintError("STTN 推理失败。请检查显卡驱动和可用显存，或改用文字水印模式。") from exc


def predictions(model: SubtitleModel, strips: Iterable[np.ndarray]) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """Blend two frames of overlap between windows, resetting on a scene cut."""
    pending: list[np.ndarray] = []
    tail: np.ndarray | None = None
    previous = None

    def flush(final: bool) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        nonlocal tail
        if not pending:
            return
        if final and tail is not None and len(pending) == len(tail):
            result = tail
        else:
            result = _predict(model, pending)
            if tail is not None:
                for i, old in enumerate(tail):
                    mix = (i + 1) / (len(tail) + 1)
                    result[i] = cv2.addWeighted(old, 1 - mix, result[i], mix, 0)
        take = len(pending) if final else BATCH - 2
        yield from zip(pending[:take], result[:take])
        del pending[:take]
        tail = None if final else result[take:].copy()

    for frame in strips:
        small = cv2.resize(frame, (64, 12), interpolation=cv2.INTER_AREA)
        if previous is not None and sum(cv2.mean(cv2.absdiff(previous, small))[:3]) / 3 > 34:
            yield from flush(True)
        pending.append(frame)
        previous = small
        if len(pending) == BATCH:
            yield from flush(False)
    yield from flush(True)
