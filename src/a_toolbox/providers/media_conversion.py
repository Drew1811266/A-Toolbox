"""Bounded, local FFmpeg and ffprobe I/O for the directed media conversions."""

import json
import subprocess
from contextlib import contextmanager

from a_toolbox.contracts import ToolError


def file_input(demuxer):
    args = ["-protocol_whitelist", "file", "-f", demuxer]
    if demuxer == "mov":
        args.extend(["-enable_drefs", "0", "-use_absolute_path", "0"])
    return args


@contextmanager
def engine_output(command):
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError as exc:
        raise ToolError(
            "dependency_unavailable",
            "Restore the configured FFmpeg and ffprobe executables.",
        ) from exc
    with process:
        try:
            yield process.stdout
            if process.wait():
                raise ToolError(
                    "invalid_file",
                    "The media engine could not read or convert this file.",
                )
        finally:
            if process.poll() is None:
                process.kill()


def probe(
    context,
    path,
    demuxer,
    entries,
    *,
    hash_data=False,
    max_pixels=None,
    count_packets=False,
):
    command = [
        context.engines["ffprobe"],
        "-v",
        "error",
        *file_input(demuxer),
        *(["-max_pixels", str(max_pixels)] if max_pixels is not None else []),
        *(["-count_packets"] if count_packets else []),
        *(["-show_data_hash", "sha256"] if hash_data else []),
        "-show_entries",
        entries,
        "-of",
        "json",
        path,
    ]
    with engine_output(command) as stream:
        # The probe selects scalar properties. Excessive tracks or metadata cannot
        # become an unbounded JSON allocation in the worker.
        budget = 256 * 1024
        metadata = stream.read(budget + 1)
        if len(metadata) > budget:
            raise ToolError(
                "unsupported_format",
                "The file has too many streams or metadata entries.",
            )
    try:
        return json.loads(metadata)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ToolError(
            "invalid_file", "The media properties could not be read."
        ) from exc


def write_media(context, source, demuxer, output, muxer, options):
    command = [
        context.engines["ffmpeg"],
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        *file_input(demuxer),
        "-i",
        source,
        *options,
        "-f",
        muxer,
        output,
    ]
    with engine_output(command) as stream:
        while stream.read(65536):
            pass
    if output.stat().st_size > context.max_output_bytes:
        raise ToolError("size_limit", "The export exceeds the output size limit.")
