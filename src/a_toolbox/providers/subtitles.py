"""Bounded, offline multilingual speech recognition on the source playback timeline."""

import json
import re
import subprocess
import sys
import wave
from array import array
from fractions import Fraction
from pathlib import Path

from a_toolbox import models
from a_toolbox.contracts import Product, ToolError

from .media import execute, video_stream

MAX_SECONDS = 30 * 60
CHUNK_SECONDS = 120
RATE = 16000


def start_time(stream):
    return int(stream.get("start_pts", 0)) * Fraction(stream["time_base"])


def decode_audio(exe, source, wav_path, ctx, options, streams):
    tracks = [s for s in streams if s.get("codec_type") == "audio"]
    if not tracks:
        raise ToolError("no_audio", "This file has no audio track to transcribe.")
    audio = tracks[0]
    codec = audio.get("codec_name", "")
    offset = 0
    if source.suffix == ".mp4":
        video = video_stream(streams, ctx.max_pixels)
        audio = next((s for s in tracks if s.get("codec_name") in {"aac", "mp3"}), None)
        if audio is None:
            raise ToolError("unsupported_format", "Use an MP4 with AAC or MP3 audio.")
        offset = round(1000 * (start_time(audio) - start_time(video)))
    elif not (codec.startswith("pcm_") if source.suffix == ".wav" else codec == "mp3"):
        raise ToolError("unsupported_format", "Use a PCM WAV or an MP3 recording.")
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
            f"0:{audio['index']}",
            "-vn",
            "-af",
            f"asetpts=PTS-STARTPTS,aresample={RATE}:async=1:first_pts=0",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-t",
            str(MAX_SECONDS + 1),
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            str(wav_path),
        ]
    )
    with wave.open(str(wav_path), "rb") as wav:
        count = wav.getnframes()
        if count > MAX_SECONDS * RATE:
            raise ToolError(
                "size_limit",
                "Subtitle generation accepts up to 30 minutes of decoded audio.",
            )
        # Digital silence has an unambiguous answer, even when an ASR model hallucinates text.
        if not any(any(chunk) for chunk in iter(lambda: wav.readframes(RATE), b"")):
            raise ToolError("no_speech", "The selected audio track is silent.")
    return offset, round(count * 1000 / RATE)


def timestamp(ms):
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def cues(segments, offset, duration):
    result = []
    last = 0
    for segment in segments:
        text = " ".join(segment["text"].split())
        if not text or re.fullmatch(
            r"\[(?:BLANK_AUDIO|silence|music)\]", text, re.IGNORECASE
        ):
            continue
        begin, end = (segment["offsets"][k] for k in ("from", "to"))
        if type(begin) is not int or type(end) is not int or end < begin:
            raise ValueError("Invalid segment offsets")
        begin = max(0, offset + begin, last)
        end = max(0, offset + min(duration, end))
        if end > begin:
            result.append((begin, end, text))
            last = end
    return result


def speech_chunks(path):
    with wave.open(str(path), "rb") as recording:
        total = recording.getnframes()
        if total <= CHUNK_SECONDS * RATE:
            yield path, 0, round(total * 1000 / RATE)
            return
        scratch = path.with_name("speech-chunk.wav")
        start = 0
        block = RATE // 20
        while start < total:
            end = min(total, start + CHUNK_SECONDS * RATE)
            if end < total:
                # Pick a quiet 50 ms boundary in the last four seconds of the chunk.
                edge = end - 4 * RATE
                recording.setpos(edge)
                samples = array("h", recording.readframes(4 * RATE))
                if sys.byteorder != "little":
                    samples.byteswap()
                point = min(
                    range(0, len(samples), block),
                    key=lambda i: sum(
                        abs(sample) for sample in samples[i : i + block : 8]
                    ),
                )
                end = edge + point + block // 2
            recording.setpos(start)
            data = recording.readframes(end - start)
            # Skip digital silence without moving the timeline. Keep 200 ms around speech.
            nonzero = [
                i
                for i in range(0, len(data), block * 2)
                if any(data[i : i + block * 2])
            ]
            cuts = [0] + [
                i
                for i in range(1, len(nonzero))
                if nonzero[i] - nonzero[i - 1] > 4 * RATE
            ]
            for lo, hi in zip(cuts, [*cuts[1:], len(nonzero)]):
                if lo == hi:
                    continue
                first = max(0, nonzero[lo] // 2 - RATE // 5)
                last = min(end - start, nonzero[hi - 1] // 2 + block + RATE // 5)
                with wave.open(str(scratch), "wb") as output:
                    output.setparams((1, 2, RATE, 0, "NONE", ""))
                    output.writeframes(data[first * 2 : last * 2])
                yield (
                    scratch,
                    round((start + first) * 1000 / RATE),
                    round((last - first) * 1000 / RATE),
                )
            start = end


def recognize(wav_path, prefix, ctx, language, offset, duration):
    result = prefix.with_suffix(".json")
    result.unlink(missing_ok=True)
    run = subprocess.run(
        [
            ctx.engines["whisper-cli"],
            "-m",
            ctx.speech_model,
            "-f",
            str(wav_path),
            "-l",
            language,
            "-ng",
            "-t",
            "4",
            # Reusing earlier text can collapse a repeated passage into one occurrence.
            "--max-context",
            "0",
            "-ml",
            "48",
            "-sow",
            "-sns",
            "-oj",
            "-of",
            str(prefix),
        ],
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if run.returncode or not result.is_file():
        raise ToolError(
            "conversion_failed",
            "The local speech engine could not transcribe this recording.",
        )
    if result.stat().st_size > 4 * 1024 * 1024:
        raise ToolError(
            "size_limit", "The speech engine produced an oversized transcript."
        )
    try:
        segments = json.loads(result.read_bytes())["transcription"]
        return cues(segments, offset, duration)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ToolError(
            "invalid_output", "The speech engine returned an unreadable transcript."
        ) from exc


def generate(exe, source, output, ctx, options, streams, language):
    name = ctx.versions["speech_model"]
    pack = models.PACKS[name]
    if not ctx.speech_model or not models.verified(Path(ctx.speech_model), pack):
        raise ToolError(
            "dependency_unavailable",
            "The configured speech weights are missing or have changed.",
            f"Run a-toolbox models install {name}.",
        )
    wav_path = source.parent / "decoded.wav"
    offset, duration = decode_audio(exe, source, wav_path, ctx, options, streams)
    timed = []
    processed = 0
    for chunk, start, length in speech_chunks(wav_path):
        segments = recognize(
            chunk, source.parent / "transcript", ctx, language, offset + start, length
        )
        for begin, end, text in segments:
            if timed:
                begin = max(begin, timed[-1][1])
            if begin < end:
                timed.append((begin, end, text))
        processed += 1
    if not timed:
        raise ToolError("no_speech", "The speech engine found no usable spoken cues.")
    blocks = [
        f"{index}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n"
        for index, (start, end, text) in enumerate(timed, 1)
    ]
    rendered = "\n".join(blocks)
    output.write_text(rendered, encoding="utf-8", newline="\n")
    if output.read_text(encoding="utf-8") != rendered:
        raise ToolError("invalid_output", "The subtitle file could not be verified.")
    return Product(
        {
            "cue_count": len(timed),
            "language": language,
            "duration_ms": duration,
            "transcribed_chunks": processed,
            "first_cue_ms": timed[0][0],
            "last_cue_end_ms": timed[-1][1],
            "model": name,
            "model_revision": models.REVISION,
            "model_sha256": pack.sha256,
        },
        "whisper.cpp",
        ctx.versions["whisper.cpp"],
    )
