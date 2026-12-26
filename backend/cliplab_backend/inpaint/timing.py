"""Keep variable-rate screen recordings and phone clips synchronized with audio."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import subprocess

import numpy as np

from cliplab_backend.config import settings


@dataclass(frozen=True)
class FrameTiming:
    source: Path
    time_base: Fraction
    frames: int
    duration: float
    final_duration: int

    def overlay(self, filters: str = "", x: int = 0, y: int = 0) -> str:
        # Raw frames from Python have only a sequence number. Restore the
        # PTS before overlay, keeping the original video as the master clock.
        return (
            f"[1:v]{filters}setpts=N,fsync=file=frames.map[patch];"
            "[0:v:0]setpts=PTS-STARTPTS[base];"
            f"[base][patch]overlay={x}:{y}:eof_action=pass:repeatlast=0[out]"
        )

    def encoder_flags(self) -> list[str]:
        # Keep packet order predictable. The raw stream has no final frame
        # duration, so carry the last sample duration from the original.
        duration = rf"setts=duration=if(eq(N\,{self.frames - 1})\,{self.final_duration}\,DURATION)"
        return ["-fps_mode", "passthrough", "-enc_time_base", str(self.time_base),
                "-bf", "0", "-bsf:v", duration]


def variable_timing(source: Path, work: Path, fps: float) -> FrameTiming | None:
    # Stream-copy packet metadata with the already bundled FFmpeg. This scan
    # does not decode a second set of images or require a system ffprobe.
    command = [
        settings.resolve_ffmpeg_path(), "-nostdin", "-v", "error", "-i", str(source),
        "-map", "0:v:0", "-c:v", "copy", "-f", "framecrc", "pipe:1",
    ]
    timestamps = array("q")
    unit = None
    last_pts = last_duration = 0
    try:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as scan:
            assert scan.stdout is not None
            for line in scan.stdout:
                if line.startswith(b"#tb 0:"):
                    unit = Fraction(line.partition(b":")[2].decode("ascii").strip())
                elif line.startswith(b"0,"):
                    _, _, pts, duration, *_ = line.split(b",", 4)
                    stamp = int(pts)
                    if stamp >= 0:
                        timestamps.append(stamp)
                        if stamp >= last_pts:
                            last_pts, last_duration = stamp, int(duration)
        if scan.returncode or not unit or len(timestamps) < 2:
            return None
    except (OSError, ValueError, OverflowError, ZeroDivisionError):
        # Some older containers do not provide one usable PTS per packet.
        return None

    times = np.frombuffer(timestamps, dtype=np.int64)
    times.sort()  # B-frames arrive in decode order.
    times -= times[0]
    if np.any(times[1:] <= times[:-1]):
        return None
    expected = np.arange(len(times)) / fps
    if np.max(np.abs(times * float(unit) - expected)) <= max(.001, float(unit)):
        return None
    # A relative filename avoids putting arbitrary user paths into the filter expression.
    with (work / "frames.map").open("w", encoding="ascii", newline="\n") as output:
        for index, stamp in enumerate(times):
            output.write(f"{index} {stamp} {unit.numerator}/{unit.denominator}\n")
    final_duration = last_duration if last_duration > 0 else int(times[-1] - times[-2])
    duration = float((int(times[-1]) + final_duration) * unit)
    return FrameTiming(source.resolve(), unit, len(times), duration, final_duration)
