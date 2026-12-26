"""Local text masking and motion-compensated restoration for manually selected regions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

import cv2
import numpy as np

Rect = tuple[int, int, int, int]  # left, top, right (exclusive), bottom (exclusive)


def context_rect(rect: Rect, width: int, height: int) -> Rect:
    """Read surrounding pixels for alignment and filling, never write to this margin."""
    left, top, right, bottom = rect
    margin = max(28, min(96, (bottom - top) * 3 // 4))
    return max(0, left - margin), max(0, top - margin), min(width, right + margin), min(height, bottom + margin)


def _ellipse(radius: int) -> np.ndarray:
    d = 2 * radius + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


def _components(binary: np.ndarray) -> np.ndarray:
    """Exclude isolated compression specks and long lines crossing the frame."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
    if count < 2:
        return np.zeros_like(binary)
    w, h, area = stats[:, 2], stats[:, 3], stats[:, 4]
    keep = (area >= 5) & (h >= 3) & (w <= 12 * h) & (h <= 22 * w)
    keep &= (h < .95 * binary.shape[0]) | (w >= .12 * binary.shape[0])
    keep[0] = False
    return keep[labels].astype(np.uint8)


def _strokes(gray: np.ndarray, radius: int) -> np.ndarray:
    """Find both polarities of narrow strokes, including semi-transparent lettering."""
    kernel = _ellipse(radius)
    light = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    dark = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)
    bright = ((gray >= 201) & (light > 21)) | ((gray >= 148) & (light > 54))
    shadow = ((gray <= 51) & (dark > 20)) | ((gray <= 98) & (dark > 54))
    strokes = _components(bright.astype(np.uint8)) | _components(shadow.astype(np.uint8))
    # A horizon passing through a letter is not part of its outline.
    strong = strokes & ((gray >= 218) | (gray <= 37)).astype(np.uint8)
    if cv2.countNonZero(strong) > .44 * cv2.countNonZero(strokes):
        strokes &= cv2.dilate(strong, _ellipse(2))
    return strokes


def text_masks(grays: list[np.ndarray], rect: Rect) -> list[np.ndarray]:
    """Build a per-shot template, then require evidence on each individual frame.

    The template rejects passing texture. A temporarily absent overlay must not
    cause reconstruction on clean frames, even in the middle of a shot.
    """
    x, y, right, bottom = rect
    height = bottom - y
    radius = max(3, min(9, round(height / 10)))
    samples = [gray[y:bottom, x:right] for gray in grays]
    strokes = [_strokes(sample, radius) for sample in samples]
    counts = np.sum(strokes, axis=0, dtype=np.uint16)
    persistent = (counts >= max(1, round(len(strokes) * .4))).astype(np.uint8)
    near_template = cv2.dilate(persistent, _ellipse(2))
    population = cv2.countNonZero(persistent)
    dilation = _ellipse(max(1, min(4, round(height / 35))))
    masks = []
    for index, stroke in enumerate(strokes):
        core = persistent & stroke
        present = cv2.countNonZero(core) >= max(5, population * .28)
        # Changing text may be present for only part of a shot. Keep strong
        # strokes supported by a neighboring frame at the same screen position.
        neighboring = np.zeros_like(stroke)
        if index:
            neighboring |= strokes[index - 1]
        if index + 1 < len(strokes):
            neighboring |= strokes[index + 1]
        sample = samples[index]
        sharp = stroke & neighboring & ((sample >= 221) | (sample <= 29)).astype(np.uint8)
        if present:
            core = persistent | (stroke & near_template) | sharp
        else:
            core = sharp
        mask = np.zeros_like(grays[index])
        if cv2.countNonZero(core) >= 6:
            mask[y:bottom, x:right] = cv2.dilate(core, dilation) * 255
        masks.append(mask)
    return masks


@dataclass
class Shot:
    start: int
    stop: int
    # Each matrix maps a point in the first frame of the shot to that frame.
    positions: list[np.ndarray]


def _camera_motion(previous: np.ndarray, current: np.ndarray, outside: np.ndarray) -> np.ndarray | None:
    """Estimate background motion from features outside the user selection."""
    points = cv2.goodFeaturesToTrack(previous, maxCorners=100, qualityLevel=.012,
                                    minDistance=5, mask=outside, blockSize=5)
    if points is None or len(points) < 6:
        return None
    matched, status, error = cv2.calcOpticalFlowPyrLK(
        previous, current, points, None, winSize=(17, 17), maxLevel=2,
        criteria=(cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 15, .03),
    )
    ok = (status.ravel() != 0) & (error.ravel() < 22)
    if np.count_nonzero(ok) < 6:
        return None
    matrix, inliers = cv2.estimateAffinePartial2D(
        points[ok], matched[ok], method=cv2.RANSAC, ransacReprojThreshold=1.5, maxIters=80,
    )
    if matrix is None or inliers.sum() < max(5, ok.sum() * .5):
        return None
    scale = float(np.hypot(*matrix[0, :2]))
    if not .92 <= scale <= 1.08 or abs(matrix[1, 0]) > .12:
        return None
    # The median is less prone to drift for a simple camera pan.
    shifts = (matched[ok] - points[ok]).reshape(-1, 2)[inliers.ravel() != 0]
    delta = np.median(shifts, axis=0)
    if np.percentile(np.linalg.norm(shifts - delta, axis=1), 80) < .45:
        matrix = np.array([[1., 0., delta[0]], [0., 1., delta[1]]])
    return np.vstack((matrix, [0., 0., 1.]))


def shots(grays: list[np.ndarray], rect: Rect) -> Iterator[Shot]:
    """Break the reference window on cuts or loss of alignment."""
    x, y, right, bottom = rect
    outside = np.full_like(grays[0], 255)
    outside[y:bottom, x:right] = 0
    start, transforms = 0, [np.eye(3)]
    previous = grays[0]
    for i, current in enumerate(grays[1:], 1):
        change = cv2.mean(cv2.absdiff(previous, current), mask=outside)[0]
        if change < 1.2:
            motion = np.eye(3)
        elif change > 52:
            motion = None
        else:
            motion = _camera_motion(previous, current, outside)
            if motion is None and change < 9:
                motion = np.eye(3)
        if motion is None:
            yield Shot(start, i, transforms)
            start, transforms = i, [np.eye(3)]
        else:
            transforms.append(motion @ transforms[-1])
        previous = current
    yield Shot(start, len(grays), transforms)


def restore_frame(
    crops: list[np.ndarray], masks: list[np.ndarray], positions: list[np.ndarray],
    index: int, rect: Rect,
) -> np.ndarray:
    """Recover visible background from aligned neighbors, inpaint only the holes left over."""
    original = crops[index]
    mask = masks[index]
    if not cv2.countNonZero(mask):
        return original
    x, y, right, bottom = rect
    # A small ring of known pixels is used to validate each candidate.
    height, width = mask.shape
    l, t = max(0, x - 10), max(0, y - 10)
    r, b = min(width, right + 10), min(height, bottom + 10)
    target = original[t:b, l:r]
    missing = mask[t:b, l:r] > 0
    best = np.full(missing.shape, 19., np.float32)
    result = original.copy()
    out = result[t:b, l:r]
    to_first = np.linalg.inv(positions[index]) @ np.array([[1., 0., l], [0., 1., t], [0., 0., 1.]])
    for step in (1, 3, 6, 10, 15):
        for j in (index - step, index + step):
            if not 0 <= j < len(crops):
                continue
            matrix = (positions[j] @ to_first)[:2]
            size = (r - l, b - t)
            projected_mask = cv2.warpAffine(masks[j], matrix, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                            borderValue=255)
            visible = projected_mask == 0
            candidates = visible & missing
            if not candidates.any():
                continue
            ref = cv2.warpAffine(crops[j], matrix, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            known = (~missing & visible).astype(np.float32)
            diff = cv2.cvtColor(cv2.absdiff(target, ref), cv2.COLOR_BGR2GRAY)
            # Prefer the neighboring patch that best agrees with the clean
            # pixels we can see. Disocclusions and foreground motion lose here.
            support = cv2.blur(known, (17, 17))
            error = cv2.blur(diff * known, (17, 17)) / np.maximum(support, .01)
            # With a coherent pan the nearest visible background can be
            # further away than the local window. Validate a wider overlap.
            weak = support <= .12
            if (weak & candidates).any():
                ring = cv2.blur(known, (43, 43))
                wide_error = cv2.blur(diff * known, (43, 43)) / np.maximum(ring, .01)
                error[weak] = np.where(ring[weak] > .1, wide_error[weak] + 2, 255.)
            error += step * .25
            better = candidates & (error < best)
            best[better] = error[better]
            out[better] = ref[better]
        if np.all(best[missing] < 6):
            break
    holes = mask.copy()
    holes[t:b, l:r][best < 19] = 0
    if cv2.countNonZero(holes):
        result = cv2.inpaint(result, holes, 3, cv2.INPAINT_TELEA)
    return result
