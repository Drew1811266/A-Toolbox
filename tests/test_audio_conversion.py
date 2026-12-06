import hashlib
import shutil
import struct
import subprocess
import wave
from dataclasses import replace

import pytest
from conftest import invoke, require

from a_toolbox.contracts import ToolError
from a_toolbox.runtime import Runtime


def extensible_wav(path, samples, *, rate=96000, bits=16, mask=3):
    # WAVE_FORMAT_EXTENSIBLE with two 16-bit slots and an explicit PCM subformat.
    fmt = struct.pack("<HHIIHHHHI", 0xFFFE, 2, rate, rate * 4, 4, 16, 22, bits, mask)
    fmt += bytes.fromhex("0100000000001000800000aa00389b71")
    body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(samples)) + samples
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def ffmpeg(service, *args):
    return subprocess.check_output(
        [service.registry.engines["ffmpeg"], "-nostdin", "-v", "error", *args],
        stdin=subprocess.DEVNULL,
        timeout=30,
    )


@pytest.mark.parametrize(
    "stereo", [False, True], ids=["reference-mono", "extensible-stereo"]
)
def test_round_trip_preserves_each_sample_in_channel_order(service, stereo):
    assert any(row.task.name == "audio_convert" for row in service.registry.rows)
    require(service, "audio_convert")
    root = service.workspace.root
    if stereo:
        src = root / "stereo.WAV"
        rate, channels = 96000, 2
        pcm = struct.pack("<hhhh", -32768, 32767, -123, 456) * 3000
        extensible_wav(src, pcm)
    else:
        src = root / "interview.wav"
        rate, channels = 48000, 1
        with wave.open(str(src), "rb") as wav:
            pcm = wav.readframes(wav.getnframes())
    original = hashlib.sha256(src.read_bytes()).digest()
    path = src.name
    for source_format, target, mime in (
        ("wav", "flac", "audio/flac"),
        ("flac", "wav", "audio/wav"),
    ):
        result = invoke(service, "audio_convert", path=path, target_format=target)
        path = result["output"]["path"]
        assert result["output"]["mime_type"] == mime
        assert result["engine"]["name"] == "FFmpeg"
        assert (
            ffmpeg(service, "-i", root / path, "-c:a", "pcm_s16le", "-f", "s16le", "-")
            == pcm
        )
        props = result["properties"]
        assert (props["source_format"], props["target_format"]) == (
            source_format,
            target,
        )
        assert (
            props["channels"],
            props["sample_rate_hz"],
            props["samples_per_channel"],
        ) == (channels, rate, len(pcm) // (channels * 2))
        assert props["pcm_sha256"] == hashlib.sha256(pcm).hexdigest()
    assert hashlib.sha256(src.read_bytes()).digest() == original


@pytest.mark.parametrize(
    "profile",
    [
        "pcm24",
        "float",
        "flac24",
        "extensible12",
        "wrong-speakers",
        "cover-art",
        "spoof-wav",
        "spoof-flac",
        "truncated-wav",
    ],
)
def test_refuses_unqualified_or_mislabeled_audio(service, profile):
    require(service, "audio_convert")
    root = service.workspace.root
    src = root / (
        "source.flac"
        if profile in {"flac24", "cover-art", "spoof-flac"}
        else "source.wav"
    )
    code = "unsupported_format"
    if profile in {"pcm24", "float", "flac24"}:
        options = {
            "pcm24": ["-c:a", "pcm_s24le"],
            "float": ["-c:a", "pcm_f32le"],
            "flac24": [
                "-c:a",
                "flac",
                "-sample_fmt",
                "s32",
                "-bits_per_raw_sample",
                "24",
            ],
        }
        ffmpeg(
            service, "-i", root / "interview.wav", "-t", "0.2", *options[profile], src
        )
    elif profile in {"extensible12", "wrong-speakers"}:
        extensible_wav(
            src,
            bytes(1024),
            bits=12 if profile == "extensible12" else 16,
            mask=3 if profile == "extensible12" else 12,
        )
    elif profile == "cover-art":
        ffmpeg(
            service,
            "-i",
            root / "interview.wav",
            "-i",
            root / "alpha.png",
            "-map",
            "0:a",
            "-map",
            "1:v",
            "-c:a",
            "flac",
            "-c:v",
            "copy",
            "-disposition:v",
            "attached_pic",
            src,
        )
    elif profile == "truncated-wav":
        src.write_bytes((root / "interview.wav").read_bytes()[:-2048])
        code = "invalid_file"
    else:
        shutil.copyfile(
            root / ("interview.mp3" if profile == "spoof-wav" else "interview.wav"), src
        )
        code = "invalid_file"
    target = "wav" if src.suffix == ".flac" else "flac"
    with pytest.raises(ToolError) as caught:
        invoke(service, "audio_convert", path=src.name, target_format=target)
    assert caught.value.code == code
    assert not list((root / "exports").glob("[0-9a-f]*"))


def test_small_compressed_input_and_output_still_obey_decoded_byte_limit(service):
    require(service, "audio_convert")
    root = service.workspace.root
    src = root / "silence.wav"
    with wave.open(str(src), "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(96000))
    ffmpeg(service, "-i", src, root / "silence.flac")
    cap = 16384
    assert (root / "silence.flac").stat().st_size < cap
    limits = replace(service.settings.limits, max_output_bytes=cap)
    bounded = Runtime(replace(service.settings, limits=limits), service.registry)
    for name, target in (("silence.wav", "flac"), ("silence.flac", "wav")):
        with pytest.raises(ToolError) as caught:
            invoke(bounded, "audio_convert", path=name, target_format=target)
        assert caught.value.code == "size_limit"
    assert not list((root / "exports").glob("[0-9a-f]*"))
