import subprocess
from unittest.mock import Mock

import cv2
from imageio_ffmpeg import get_ffmpeg_exe
import numpy as np

from cliplab_backend.inpaint.temporal import context_rect, text_masks
from cliplab_backend.schemas import WatermarkRegion
from cliplab_backend.services.watermark import (
    _video_writer,
    build_watermark_output_path,
    clamp_region,
)


def test_clamp_region_maps_normalized_coordinates():
    region = WatermarkRegion(x=0.25, y=0.5, width=0.2, height=0.1)
    assert clamp_region(region, 1000, 500) == (250, 250, 450, 300)


def test_text_mask_does_not_expand_the_selected_area_or_replace_the_whole_box():
    frames = [np.full((120, 200), 110, np.uint8) for _ in range(5)]
    for frame in frames[1:-1]:
        cv2.putText(frame, "ABC", (57, 64), cv2.FONT_HERSHEY_SIMPLEX, .8, 255, 2)
    masks = text_masks(frames, (50, 40, 120, 70))
    assert not masks[0].any() and not masks[-1].any()
    for mask in masks[1:-1]:
        assert 0 < cv2.countNonZero(mask) < 70 * 30
        mask[40:70, 50:120] = 0
        assert not mask.any()


def test_read_only_context_stays_compact_and_clipped_at_corner():
    left, top, right, bottom = context_rect((250, 130, 310, 168), 320, 180)
    assert 0 <= left < 250 and 0 <= top < 130
    assert (right, bottom) == (320, 180)
    assert right - left < 140


def test_build_watermark_output_path_defaults_to_input_directory(tmp_path):
    input_path = tmp_path / "demo.mp4"
    input_path.write_bytes(b"video")

    output_path = build_watermark_output_path(str(input_path), "")

    assert output_path.parent == tmp_path
    assert output_path.name == "demo_no_watermark.mp4"


def test_bundled_encoder_is_preferred_and_preserves_bgr_channels(tmp_path, monkeypatch):
    disabled = Mock(side_effect=AssertionError("unexpected OpenCV fallback"))
    monkeypatch.setattr(cv2, "VideoWriter", disabled)
    target = tmp_path / "片段 1.mp4"
    width, height = 160, 90
    blue = np.full((height, width, 3), (240, 0, 0), dtype=np.uint8)
    with _video_writer(target, 30000 / 1001, (width, height)) as write:
        for _ in range(3):
            write(blue)
    disabled.assert_not_called()
    raw = subprocess.check_output([
        get_ffmpeg_exe(), "-v", "error", "-xerror", "-i", str(target),
        "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1",
    ], timeout=15)
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(3, height, width, 3)
    assert frames[:, :, :, 0].mean() > 220
    assert frames[:, :, :, 2].mean() < 10
