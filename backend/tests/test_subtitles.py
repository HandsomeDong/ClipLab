"""Small deterministic fixtures. No accounts, downloads or hardware required."""

from fractions import Fraction
from io import BytesIO
from pathlib import Path
import subprocess

import cv2
from imageio_ffmpeg import get_ffmpeg_exe
import numpy as np
import pytest

from cliplab_backend.config import settings
from cliplab_backend.inpaint import subtitle, subtitle_video
from cliplab_backend.inpaint.detail import DetailRecovery, Patch
from cliplab_backend.inpaint.sttn import STTNInpaintError
from cliplab_backend.inpaint.subtitle import BATCH, HEIGHT, WIDTH, predictions, subtitle_alpha
from cliplab_backend.inpaint.subtitle_video import Band, _strips
from cliplab_backend.schemas import WatermarkRegion
from cliplab_backend.services.model_manager import ModelManager
from cliplab_backend.services.watermark import WatermarkService


def strip(fill=55):
    return np.full((HEIGHT, WIDTH, 3), fill, dtype=np.uint8)


def test_band_uses_full_width_and_clips_at_bottom():
    band = Band.for_selection((2560, 1440), (550, 1216, 1998, 1440))
    assert (band.width, band.height, band.top) == (2560, 480, 960)
    assert band.model_rect == (137, 64, 500, 120)
    portrait = Band.for_selection((1080, 1920), (53, 1537, 1027, 1783))
    x, y, r, b = portrait.selection
    assert x >= 53 and y >= 1537 and r <= 1027 and b <= 1783
    assert 0 <= portrait.top <= y < b <= portrait.top + portrait.height <= 1920
    assert all(v % 2 == 0 for v in portrait.selection)
    with pytest.raises(ValueError, match="过小"):
        Band.for_selection((1280, 720), (100, 200, 101, 201))


def test_alpha_rejects_unrelated_texture_and_preserves_frames_without_text():
    frame = strip()
    repaired = strip()
    cv2.line(frame, (0, 61), (600, 61), (225, 225, 225), 1)
    rect = (140, 40, 490, 108)
    assert not subtitle_alpha(frame, repaired, rect).any()
    cv2.putText(frame, "CLIP LAB", (243, 93), cv2.FONT_HERSHEY_DUPLEX, .85, (255, 255, 255), 2)
    cv2.putText(frame, "KEEP", (3, 96), cv2.FONT_HERSHEY_DUPLEX, .85, (255, 255, 255), 2)
    mask = subtitle_alpha(frame, repaired, rect)
    assert mask[75:90, 250:348].mean() > 185
    assert not mask[:, :140].any() and not mask[:, 490:].any()
    assert not mask[:40].any() and not mask[108:].any()
    assert not subtitle_alpha(frame, frame, rect).any()


class TestModel:
    engine = "sttn_test"

    def predict(self, batch):
        assert batch.shape == (BATCH, HEIGHT, WIDTH, 3)
        assert np.ptp(batch[:, 0, 0, 0]) < 50, "window contains an unrelated shot"
        return batch.copy()


@pytest.mark.parametrize("length", [1, 2, 5, 6, 7, 8, 10, 12, 23])
def test_window_preserves_every_frame_across_a_cut(length):
    values = list(range(length)) + list(range(205, 205 + length))
    actual = list(predictions(TestModel(), (strip(v) for v in values)))
    assert [int(original[0, 0, 0]) for original, _ in actual] == values
    assert [int(output[0, 0, 0]) for _, output in actual] == values


def test_partial_strip_aborts_instead_of_publishing_a_short_video():
    with pytest.raises(ValueError, match="中断"):
        list(_strips(BytesIO(strip().tobytes() + b"short")))


def test_legacy_marker_and_incomplete_graph_do_not_report_sttn(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "app_data", str(tmp_path))
    old_marker = settings.models_dir / "sttn_auto.builtin"
    old_marker.write_text("builtin", encoding="utf-8")
    graph = tmp_path / "sttn.onnx"
    graph.write_bytes(b"not a verified model")
    monkeypatch.setattr(subtitle, "graph_path", lambda: graph)
    models = ModelManager()
    assert not models.list_by_id("sttn_auto").installed
    assert models.list_by_id("sttn_auto").downloadStatus == "idle"
    assert models.list_by_id("opencv_motion").installed
    with pytest.raises(STTNInpaintError):
        subtitle.load_subtitle_model()
    assert old_marker.exists()


class FixedModel:
    engine = "sttn_test"

    def predict(self, batch):
        result = np.zeros_like(batch)
        result[:, :, :, 0] = 240  # red in model RGB
        return result


def clip(tmp_path):
    path = tmp_path / "原片 测试.mp4"
    subprocess.run([
        get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=24:d=1",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ], check=True, timeout=15)
    return path


def test_overlay_color_position_short_audio_and_unique_output(tmp_path, monkeypatch):
    source = clip(tmp_path)
    before = source.read_bytes()
    region = WatermarkRegion(x=.25, y=.7, width=.5, height=.2)
    existing = tmp_path / "原片 测试_no_watermark.mp4"
    existing.write_bytes(b"keep")
    service = WatermarkService()
    service._subtitles = FixedModel()
    progress = []
    monkeypatch.setattr(subtitle_video, "_encoder", lambda *_: ("-c:v", "libx264", "-pix_fmt", "yuv420p"))
    result = service.process(str(source), "", region, "sttn_auto", progress.append, "subtitle_all")
    assert result.engine == "sttn_test" and result.encoder == "libx264"
    assert progress == sorted(set(progress)) and progress[-1] == 100
    assert result.repaired_frames == result.total_frames == 24
    assert source.read_bytes() == before and existing.read_bytes() == b"keep"
    assert Path(result.output_path).name == "原片 测试_no_watermark (2).mp4"
    decoded = subprocess.check_output([
        get_ffmpeg_exe(), "-v", "error", "-xerror", "-i", result.output_path,
        "-map", "0:v:0", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
    ], timeout=15)
    frames = np.frombuffer(decoded, dtype=np.uint8).reshape((24, 180, 320, 3))
    assert frames[:, 130:155, 95:220, 0].mean() > 210
    assert frames[:, 130:155, 10:60, 2].mean() > 225
    assert frames[:, 45:95, :, 2].mean() > 225

    def audio(path):
        return subprocess.check_output([
            get_ffmpeg_exe(), "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "s16le", "pipe:1"
        ], timeout=15)

    assert result.audio_merged and audio(source) == audio(result.output_path)
    assert not list(tmp_path.glob(".cliplab-video-*"))


def test_model_failure_leaves_no_partial_output(tmp_path, monkeypatch):
    source = clip(tmp_path)
    service = WatermarkService()
    region = WatermarkRegion(x=.2, y=.5, width=.4, height=.3)
    service._subtitles = FixedModel()

    def fail(_):
        raise RuntimeError("no device")

    monkeypatch.setattr(service._subtitles, "predict", fail)
    with pytest.raises(STTNInpaintError, match="推理失败"):
        service.process(str(source), "", region, "sttn_auto", lambda _: None, "subtitle")
    assert set(tmp_path.iterdir()) == {source}


def test_thin_word_with_light_strokes_still_produces_a_mask():
    backdrop = strip(85)
    source = backdrop.copy()
    cv2.putText(source, "THIN TEXT", (181, 91), cv2.FONT_HERSHEY_SIMPLEX, .55, (225, 225, 225), 1, cv2.LINE_AA)
    alpha = subtitle_alpha(source, backdrop, (92, 46, 484, 104))
    assert alpha[81:89, 188:248].mean() > 180


def test_temporal_detail_preserves_single_frame_order_and_rejects_other_shots():
    clear = strip(160)
    marked = strip(30)
    alpha = np.zeros((HEIGHT, WIDTH), np.uint8)
    alpha[60:88, 226:364] = 255
    patches = [
        Patch(0, clear, clear, np.zeros_like(alpha)),
        Patch(1, marked, marked, alpha),
        Patch(2, marked, marked, alpha),
        Patch(3, clear, clear, np.zeros_like(alpha)),
    ]
    recovery = DetailRecovery(30)
    recovery._recover = lambda *_: pytest.fail("A reference from a different shot was used")
    result = list(recovery.apply(patches))
    assert [item.number for item in result] == list(range(4))
    assert np.array_equal(result[1].estimate, marked)


def test_temporal_detail_recovers_real_texture_only_when_it_matches():
    # A fixed camera with a high-frequency woven background. The model alone
    # approximates the mean color but cannot see the hidden texture.
    rng = np.random.default_rng(7)
    background = rng.integers(65, 176, size=(HEIGHT, WIDTH), dtype=np.uint8)
    background = cv2.cvtColor(background, cv2.COLOR_GRAY2RGB)
    frame = background.copy()
    cv2.putText(frame, "TEST", (258, 86), cv2.FONT_HERSHEY_DUPLEX, .8, (255, 255, 255), 2)
    alpha = np.zeros((HEIGHT, WIDTH), np.uint8)
    alpha[63:92, 250:334] = 255
    prediction = cv2.blur(background, (9, 9))
    reference = Patch(0, background, background, np.zeros_like(alpha))
    current = Patch(1, frame, prediction, alpha)
    recovery = DetailRecovery(60)
    result = list(recovery.apply([reference, current]))[1].estimate
    mask = alpha > 0
    assert cv2.absdiff(result, background)[mask].mean() < cv2.absdiff(prediction, background)[mask].mean() * .8
    # With a moving foreground entirely unlike the old texture, prefer STTN.
    other = strip(12)
    mismatch = Patch(2, other, other, alpha)
    assert np.array_equal(recovery._recover(mismatch, reference), other)


def test_reference_history_is_bounded_and_never_drops_the_tail():
    recovery = DetailRecovery(240)
    assert recovery.window <= 48
    blank = strip(80)
    alpha = np.zeros((HEIGHT, WIDTH), np.uint8)
    alpha[44:76, 100:220] = 255
    patches = (Patch(i, blank, blank, alpha) for i in range(153))
    assert [p.number for p in recovery.apply(patches)] == list(range(153))


@pytest.mark.parametrize("mode", ["smart", "subtitle_all"])
def test_variable_rate_preserves_frame_timestamps_and_duration(tmp_path, monkeypatch, mode):
    ffmpeg = get_ffmpeg_exe()
    filters = subprocess.check_output([ffmpeg, "-v", "error", "-filters"], timeout=10)
    if b" fsync " not in filters:
        pytest.skip("This FFmpeg build lacks the timeline mapping filter")
    source = tmp_path / "时间轴 #1.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=s=320x180:c=blue:r=30:d=2",
        "-vf", r"select=gte(t\,1)+not(mod(n\,3))", "-fps_mode", "vfr",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", str(source),
    ], check=True, timeout=15)
    service = WatermarkService()
    service._subtitles = FixedModel()
    monkeypatch.setattr(subtitle_video, "_encoder", lambda *_: ("-c:v", "libx264", "-pix_fmt", "yuv420p"))
    region = WatermarkRegion(x=.25, y=.68, width=.5, height=.25)
    result = service.process(str(source), "", region, "sttn_auto", lambda _: None, mode)
    assert result.total_frames == 40

    def stamps(path):
        data = subprocess.check_output([
            ffmpeg, "-v", "error", "-i", str(path), "-map", "0:v:0", "-c:v", "copy", "-f", "framecrc", "-"
        ], text=True, timeout=15)
        unit = Fraction(next(line.split(":")[1].strip() for line in data.splitlines() if line.startswith("#tb 0:")))
        items = [line.split(",") for line in data.splitlines() if line.startswith("0,")]
        return sorted((int(f[2]) * unit, int(f[3]) * unit) for f in items)

    before, after = stamps(source), stamps(result.output_path)
    assert [pts for pts, _ in before] == [pts for pts, _ in after]
    assert sum(after[-1]) == sum(before[-1]) == 2
