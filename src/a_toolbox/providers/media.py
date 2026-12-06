"""Local FFmpeg operations with decoded sample and presentation-time semantics."""

import json
import re
import subprocess
from fractions import Fraction

from a_toolbox.contracts import Product, ToolError


def execute(cmd, *, log=False):
    try:
        result = subprocess.run(
            cmd,
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError as exc:
        raise ToolError(
            "dependency_unavailable",
            "A configured media engine is missing.",
            "Restore FFmpeg and ffprobe.",
        ) from exc
    if result.returncode:
        raise ToolError("invalid_file", "The media engine could not process this file.")
    return (result.stderr if log else result.stdout).decode("utf-8", "replace")


def stream_info(source, executable):
    fmt = {".wav": "wav", ".mp3": "mp3", ".mp4": "mov"}[source.suffix]
    options = ["-protocol_whitelist", "file,pipe", "-f", fmt]
    if fmt == "mov":
        options.extend(["-enable_drefs", "0", "-use_absolute_path", "0"])
    listing = execute(
        [
            executable,
            "-v",
            "error",
            *options,
            "-show_entries",
            "stream=index,codec_name,codec_type,sample_rate,channels,width,height,time_base,start_pts,duration_ts:stream_disposition=attached_pic",
            "-of",
            "json",
            str(source),
        ]
    )
    return options, json.loads(listing).get("streams", [])


def cut_audio(exe, source, out, args, ctx, options, streams):
    start, end = args["start_ms"], args["end_ms"]
    if end <= start:
        raise ToolError("invalid_range", "The end must be after the start.")
    stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    codec = stream.get("codec_name", "")
    if not (codec == "mp3" if source.suffix == ".mp3" else codec.startswith("pcm_")):
        raise ToolError("unsupported_format", "Use a PCM WAV or MP3 recording.")
    channels, rate = int(stream.get("channels", 0)), int(stream.get("sample_rate", 0))
    if channels not in (1, 2) or rate <= 0:
        raise ToolError("unsupported_format", "Use a mono or stereo recording.")
    first = (start * rate + 999) // 1000
    last = (end * rate + 999) // 1000
    if last <= first:
        raise ToolError("invalid_range", "The interval contains no samples.")
    if (last - first) * channels * 2 > ctx.max_output_bytes:
        raise ToolError("size_limit", "The requested WAV exceeds the output limit.")
    execute(
        [
            exe,
            "-nostdin",
            "-v",
            "error",
            *options,
            "-i",
            str(source),
            "-map",
            f"0:{stream['index']}",
            "-af",
            f"atrim=start_sample={first}:end_sample={last},asetpts=N/SR/TB",
            "-map_metadata",
            "-1",
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            str(out),
        ]
    )
    # FFmpeg uses extensible WAV headers for high sample rates. ffprobe handles
    # both those files and classic PCM WAV on all supported Python versions.
    listing = execute(
        [
            ctx.engines["ffprobe"],
            "-v",
            "error",
            "-f",
            "wav",
            "-protocol_whitelist",
            "file",
            "-show_entries",
            "stream=codec_name,sample_rate,channels,duration_ts,time_base",
            "-of",
            "json",
            str(out),
        ]
    )
    verified = json.loads(listing).get("streams", [])
    if len(verified) != 1:
        raise ToolError(
            "invalid_output", "The generated WAV must contain one audio stream."
        )
    audio = verified[0]
    if (audio.get("codec_name"), audio.get("sample_rate"), audio.get("channels")) != (
        "pcm_s16le",
        str(rate),
        channels,
    ):
        raise ToolError("invalid_output", "The WAV properties do not match the source.")
    count = last - first
    measured = int(audio.get("duration_ts", 0)) * Fraction(audio["time_base"]) * rate
    if measured != count:
        raise ToolError(
            "invalid_range",
            "The requested interval extends past the end of the recording.",
        )
    return {
        "sample_rate_hz": rate,
        "channels": channels,
        "samples_per_channel": count,
        "duration_ms": count * 1000 / rate,
    }


def video_stream(streams, max_pixels):
    stream = next(
        (
            s
            for s in streams
            if s.get("codec_name") == "h264"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not stream:
        raise ToolError("unsupported_format", "The MP4 needs an H.264 video stream.")
    if stream["width"] * stream["height"] > max_pixels:
        raise ToolError("size_limit", "Video exceeds the configured pixel limit.")
    return stream


def video_frame(exe, source, out, args, ctx, options, streams):
    stream = video_stream(streams, ctx.max_pixels)
    time_ms = args["time_ms"]
    filters = (
        f"setpts=PTS-STARTPTS,select=gte(pts*TB*1000+0.0000001\\,{time_ms}),showinfo"
    )
    log = execute(
        [
            exe,
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-v",
            "info",
            *options,
            "-i",
            str(source),
            "-map",
            f"0:{stream['index']}",
            "-vf",
            filters,
            "-frames:v",
            "1",
            "-fps_mode",
            "passthrough",
            "-map_metadata",
            "-1",
            "-threads:v",
            "1",
            "-c:v",
            "png",
            "-f",
            "image2",
            str(out),
        ],
        log=True,
    )
    if not out.exists():
        raise ToolError(
            "invalid_range",
            "There is no displayed frame at or after the requested time.",
        )
    base = re.search(r"config in time_base:\s*(\d+)/(\d+)", log)
    stamp = re.search(r"\bn:\s*0\s+pts:\s*(-?\d+)", log)
    if not base or not stamp:
        raise ToolError(
            "invalid_output", "Cannot verify the selected frame's presentation time."
        )
    actual = Fraction(int(stamp[1]) * int(base[1]) * 1000, int(base[2]))
    # Reopen via ffprobe so the media provider does not require the optional image provider.
    info = json.loads(
        execute(
            [
                ctx.engines["ffprobe"],
                "-v",
                "error",
                "-f",
                "image2",
                "-pattern_type",
                "none",
                "-protocol_whitelist",
                "file,pipe",
                "-show_entries",
                "stream=codec_name,width,height",
                "-of",
                "json",
                str(out),
            ]
        )
    )["streams"][0]
    if info["codec_name"] != "png" or not info.get("width") or not info.get("height"):
        raise ToolError("invalid_output", "The generated frame is not a readable PNG.")
    return {
        "width_px": info["width"],
        "height_px": info["height"],
        "actual_time_ms": int(actual)
        if actual.denominator == 1
        else round(float(actual), 6),
    }


def run(operation, source, output, arguments, context):
    if operation == "video_convert":
        from .video_conversion import convert

        return convert(source, output, arguments, context)
    if operation == "audio_convert":
        from .audio_conversion import convert

        return convert(source, output, arguments, context)
    if operation == "text_to_speech":
        from .narration import narrate

        return narrate(source, output, arguments, context)
    exe = context.engines["ffmpeg"]
    options, streams = stream_info(source, context.engines["ffprobe"])
    if operation == "media_generate_subtitles":
        from .subtitles import generate

        return generate(
            exe,
            source,
            output,
            context,
            options,
            streams,
            arguments.get("language", "en"),
        )
    from .cuts import detect

    handler = {
        "audio_trim": cut_audio,
        "video_frame": video_frame,
        "video_detect_cuts": detect,
    }[operation]
    props = handler(exe, source, output, arguments, context, options, streams)
    return Product(props, "FFmpeg", execute([exe, "-version"]).split()[2])
