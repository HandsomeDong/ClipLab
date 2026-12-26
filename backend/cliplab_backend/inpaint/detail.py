"""Recover texture that is visible before or after a subtitle in the same shot."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Patch:
    number: int
    source: np.ndarray
    estimate: np.ndarray
    alpha: np.ndarray


def _gray(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def _texture(image: np.ndarray) -> np.ndarray:
    return cv2.absdiff(image, cv2.blur(image, (7, 7)))


def _mean(mask: np.ndarray) -> np.ndarray:
    return cv2.blur(mask.astype(np.float32), (33, 29))


class DetailRecovery:
    """Only borrow texture with evidence of a match around and between strokes."""

    def __init__(self, fps: float):
        # Only 640x120 strips are retained. Limit memory even on high-fps video.
        self.window = min(48, max(3, round(fps * .8)))
        self.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        self.flow.setFinestScale(1)
        self.flow.setVariationalRefinementIterations(1)
        self.flow.setGradientDescentIterations(12)

    def _recover(self, patch: Patch, neighbor: Patch) -> np.ndarray:
        x, y, w, h = cv2.boundingRect(patch.alpha)
        box = np.s_[max(0, y - 26):y + h + 24, max(0, x - 20):x + w + 20]
        prior = neighbor.source[box]
        alpha = patch.alpha[box]
        gray = _gray(prior)
        if min(gray.shape) < 16 or cv2.mean(_texture(gray), mask=alpha)[0] < 8:
            return patch.estimate
        original, estimate = patch.source[box], patch.estimate[box]
        source, predicted = _gray(original), _gray(estimate)
        ink = alpha > 25
        # Optical flow must follow the background, never the stationary text.
        clean = np.where(ink, predicted, source)
        if cv2.mean(cv2.absdiff(cv2.blur(clean, (15, 15)), cv2.blur(gray, (15, 15))))[0] > 26:
            return patch.estimate
        motion = cv2.blur(self.flow.calc(clean, gray, None), (9, 9))
        yy, xx = np.indices(gray.shape, dtype=np.float32)
        xx += motion[:, :, 0]
        yy += motion[:, :, 1]
        warped = cv2.remap(prior, xx, yy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        valid = (xx >= 0) & (xx < gray.shape[1] - 1) & (yy >= 0) & (yy < gray.shape[0] - 1)
        error = _gray(cv2.absdiff(original, warped))
        known = ~ink | ((cv2.absdiff(source, predicted) < 21) & (source > 18) & (source < 225))
        match = _mean(known & valid & (error < 16)) / np.maximum(_mean(known), .05)
        overlap = _mean((alpha > 200) & (error < 15))
        detail = _mean(_texture(_gray(warped)))
        color_error = _gray(cv2.absdiff(cv2.blur(estimate, (15, 15)), cv2.blur(warped, (15, 15))))
        # Reject disocclusions and moving foreground. Never import a face or
        # hand from another frame merely because the outer border is static.
        trust = np.clip((match - .48) / .30, 0, 1) * np.clip((overlap - .065) / .13, 0, 1)
        trust *= np.clip((detail - 5) / 7, 0, 1) * np.clip((30 - color_error.astype("f")) / 15, 0, 1)
        age = abs(neighbor.number - patch.number) / self.window
        trust = cv2.GaussianBlur(trust, (9, 9), 2) * valid * min(1., (1 - age) * 4)
        result = patch.estimate.copy()
        result[box] = cv2.blendLinear(warped, estimate, trust, 1. - trust)
        return result

    def apply(self, patches: Iterable[Patch]) -> Iterator[Patch]:
        pending: deque[Patch] = deque()
        previous: Patch | None = None
        last = None

        def emit(following: Patch | None) -> Patch:
            frame = pending.popleft()
            back = frame.number - previous.number if previous else self.window + 1
            ahead = following.number - frame.number if following else self.window + 1
            if previous and following and max(back, ahead) < self.window and abs(back - ahead) < 8:
                # Cross-fade at the handoff between equally near clean frames.
                amount = (back - ahead + 8) / 16
                frame.estimate = cv2.addWeighted(self._recover(frame, previous), 1 - amount,
                                                 self._recover(frame, following), amount, 0)
            elif previous and back <= ahead and back < self.window:
                frame.estimate = self._recover(frame, previous)
            elif following and ahead < self.window:
                frame.estimate = self._recover(frame, following)
            return frame

        for frame in patches:
            small = cv2.resize(frame.source, (64, 12), interpolation=cv2.INTER_AREA)
            if last is not None and sum(cv2.mean(cv2.absdiff(last, small))[:3]) / 3 > 26:
                while pending:
                    yield emit(None)
                previous = None
            last = small
            if not frame.alpha.any():
                while pending:
                    yield emit(frame)
                previous = frame
                yield frame
            else:
                pending.append(frame)
                if len(pending) >= self.window:
                    yield emit(None)
        while pending:
            yield emit(None)
