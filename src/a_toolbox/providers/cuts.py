"""Detect hard cuts on a small RGB proxy while retaining each input frame's timestamp."""

import json
import re
import subprocess
from dataclasses import dataclass
from fractions import Fraction

from a_toolbox.contracts import ToolError

from .media import video_stream


@dataclass
class Frame:
    index: int
    pts: int
    cut: bool = False
    luma: float = 0.0
    u: float = 0.0
    v: float = 0.0


HEADER = re.compile(rb"frame:(\d+)\s+pts:\s*(-?\d+)\s")
CHANNELS = {
    b"lavfi.signalstats.YAVG": "luma",
    b"lavfi.signalstats.UAVG": "u",
    b"lavfi.signalstats.VAVG": "v",
}


def frames(lines):
    current = None
    for line in lines:
        if line.startswith(b"frame:"):
            if current is not None:
                yield current
            match = HEADER.match(line)
            if not match:
                raise ToolError(
                    "invalid_file", "The video contains an unreadable frame timestamp."
                )
            current = Frame(int(match[1]), int(match[2]))
        elif current is not None:
            if line.startswith(b"lavfi.scd.time="):
                current.cut = True
            elif line.startswith(b"lavfi.signalstats.") and b"AVG=" in line:
                key, _, value = line.partition(b"=")
                if channel := CHANNELS.get(key):
                    setattr(current, channel, float(value))
    if current is not None:
        yield current


def cut_frames(sequence):
    # One-frame lookahead rejects a sudden bright or dark exposure that immediately recovers.
    before = previous = None
    returning_from_flash = False
    for current in sequence:
        if previous is not None and current.pts <= previous.pts:
            raise ToolError(
                "invalid_file", "Video timestamps must increase in display order."
            )
        if before is not None:
            flash = (
                abs(before.luma - current.luma) <= 8
                and abs(before.u - current.u) <= 8
                and abs(before.v - current.v) <= 8
                and abs(before.luma - previous.luma) >= 32
            )
            if previous.cut and not (flash or returning_from_flash):
                yield previous
            returning_from_flash = flash
        before, previous = previous, current
    if previous is None:
        raise ToolError("invalid_file", "The video contains no displayed frames.")
    if previous.index and previous.cut and not returning_from_flash:
        yield previous


def detect(exe, source, out, args, ctx, options, streams):
    stream = video_stream(streams, ctx.max_pixels)
    base = Fraction(stream["time_base"])
    filters = (
        f"settb={base.numerator}/{base.denominator},setpts=PTS-STARTPTS,"
        "scale=96:54,format=gbrp,scdet=threshold=10,format=yuv444p,"
        "signalstats,metadata=mode=print:file=-"
    )
    command = [
        exe,
        "-nostdin",
        "-v",
        "error",
        "-filter_threads",
        "1",
        *options,
        "-i",
        str(source),
        "-map",
        f"0:{stream['index']}",
        "-vf",
        filters,
        "-fps_mode",
        "passthrough",
        "-f",
        "null",
        "-",
    ]
    cuts = []
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        try:
            for frame in cut_frames(frames(process.stdout)):
                if len(cuts) >= 10000:
                    raise ToolError(
                        "size_limit", "The video exceeds the limit of 10,000 cuts."
                    )
                exact_ms = frame.pts * base * 1000
                # Truncate at nanosecond precision so a handoff cannot round past the target frame.
                time_ms = (
                    int(exact_ms)
                    if exact_ms.denominator == 1
                    else int(exact_ms * 1_000_000) / 1_000_000
                )
                cuts.append(
                    {"frame_index": frame.index, "pts": frame.pts, "time_ms": time_ms}
                )
            if process.wait():
                raise ToolError("invalid_file", "FFmpeg could not analyze the video.")
        finally:
            if process.poll() is None:
                process.kill()
    record = {
        "schema_version": 1,
        "origin": "first_displayed_frame",
        "time_base": str(base),
        "cuts": cuts,
    }
    with out.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(record, file, indent=2)
        file.write("\n")
    if json.loads(out.read_bytes()) != record:
        raise ToolError("invalid_output", "The cut list could not be verified.")
    return {
        "cut_count": len(cuts),
        "first_cut_times_ms": [cut["time_ms"] for cut in cuts[:10]],
    }
