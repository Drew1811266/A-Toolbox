"""Convert signed 16-bit PCM recordings and verify the interleaved sample bytes."""

import hashlib
import struct
from dataclasses import dataclass

from a_toolbox.contracts import Product, ToolError

from .media_conversion import engine_output, file_input, probe, write_media


@dataclass(frozen=True)
class Recording:
    rate: int
    channels: int
    samples: int | None
    flac_md5: bytes | None = None


def unsupported_audio():
    return ToolError(
        "unsupported_format",
        "Use one mono or stereo, signed 16-bit PCM WAV or FLAC recording.",
    )


def wav_info(stream, size):
    error = ToolError(
        "invalid_file", "The WAV header or audio data is incomplete or inconsistent."
    )
    header = stream.read(12)
    if len(header) != 12 or header[:4] != b"RIFF" or header[8:] != b"WAVE":
        raise ToolError(
            "invalid_file", "The file does not have a PCM WAV container signature."
        )
    if int.from_bytes(header[4:8], "little") + 8 != size:
        raise error
    fmt, data_size = None, None
    while stream.tell() < size:
        chunk = stream.read(8)
        if len(chunk) != 8:
            raise error
        kind, length = struct.unpack("<4sI", chunk)
        end = stream.tell() + length + (length % 2)
        if end > size:
            raise error
        if kind == b"fmt ":
            if fmt is not None or length < 16:
                raise error
            fmt = stream.read(min(40, length))
        elif kind == b"data":
            if data_size is not None:
                raise unsupported_audio()
            data_size = length
        stream.seek(end)
    if fmt is None or data_size is None or data_size == 0:
        raise error
    encoding, channels, rate, byte_rate, frame_size, bits = struct.unpack_from(
        "<HHIIHH", fmt
    )
    if channels not in (1, 2) or bits != 16 or encoding not in (1, 0xFFFE):
        raise unsupported_audio()
    if encoding == 0xFFFE:
        if len(fmt) < 40 or int.from_bytes(fmt[16:18], "little") < 22:
            raise error
        valid_bits, speakers = struct.unpack_from("<HI", fmt, 18)
        pcm_guid = bytes.fromhex("0100000000001000800000aa00389b71")
        if (
            valid_bits != 16
            or fmt[24:40] != pcm_guid
            or speakers not in (0, 4 if channels == 1 else 3)
        ):
            raise unsupported_audio()
    if (
        rate <= 0
        or frame_size != 2 * channels
        or byte_rate != rate * frame_size
        or data_size % frame_size
    ):
        raise error
    return Recording(rate, channels, data_size // frame_size)


def flac_info(stream):
    # STREAMINFO is always the first metadata block. A zero sample count or
    # all-zero MD5 is explicitly permitted for a stream written without a seek.
    header = stream.read(42)
    if (
        len(header) != 42
        or header[:4] != b"fLaC"
        or header[4] & 127
        or header[5:8] != b"\x00\x00\x22"
    ):
        raise ToolError(
            "invalid_file",
            "The file does not have a valid native FLAC STREAMINFO header.",
        )
    fields = int.from_bytes(header[18:26], "big")
    rate = fields >> 44
    channels = 1 + ((fields >> 41) & 7)
    bits = 1 + ((fields >> 36) & 31)
    if not rate or channels not in (1, 2) or bits != 16:
        raise unsupported_audio()
    samples = fields & ((1 << 36) - 1)
    checksum = header[26:42]
    return Recording(
        rate, channels, samples or None, checksum if any(checksum) else None
    )


def inspect_audio(context, path, fmt):
    with path.open("rb") as stream:
        info = (
            wav_info(stream, path.stat().st_size) if fmt == "wav" else flac_info(stream)
        )
    if info.samples and info.samples * info.channels * 2 > context.max_output_bytes:
        raise ToolError(
            "size_limit", "The decoded recording exceeds the output size limit."
        )
    result = probe(
        context,
        path,
        fmt,
        "stream=codec_type,codec_name,sample_fmt,channels,channel_layout,sample_rate:chapter=id",
    )
    streams = result.get("streams", [])
    if len(streams) != 1 or result.get("chapters"):
        raise unsupported_audio()
    audio = streams[0]
    if (
        audio.get("codec_type"),
        audio.get("codec_name"),
        audio.get("sample_fmt"),
        audio.get("channels"),
        audio.get("sample_rate"),
    ) != (
        "audio",
        "pcm_s16le" if fmt == "wav" else "flac",
        "s16",
        info.channels,
        str(info.rate),
    ) or audio.get("channel_layout") not in (
        None,
        "unknown",
        "mono" if info.channels == 1 else "stereo",
    ):
        raise unsupported_audio()
    return info


def pcm_signature(context, path, fmt, info):
    command = [
        context.engines["ffmpeg"],
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        *file_input(fmt),
        "-err_detect",
        "crccheck+explode",
        "-i",
        path,
        "-map",
        "0:a:0",
        "-c:a",
        "pcm_s16le",
        "-f",
        "s16le",
        "pipe:1",
    ]
    checksum = hashlib.sha256()
    flac_digest = hashlib.md5(usedforsecurity=False) if info.flac_md5 else None
    length = 0
    with engine_output(command) as stream:
        while block := stream.read(65536):
            length += len(block)
            if length > context.max_output_bytes:
                raise ToolError(
                    "size_limit", "The decoded recording exceeds the output size limit."
                )
            checksum.update(block)
            if flac_digest is not None:
                flac_digest.update(block)
    samples, partial = divmod(length, info.channels * 2)
    if (
        not samples
        or partial
        or (info.samples is not None and samples != info.samples)
        or (flac_digest is not None and flac_digest.digest() != info.flac_md5)
    ):
        raise ToolError(
            "invalid_file", "The decoded audio disagrees with the recording header."
        )
    return samples, checksum.hexdigest()


def convert(source, output, arguments, context):
    fmt, target = source.suffix[1:].lower(), arguments["target_format"]
    info = inspect_audio(context, source, fmt)
    samples, digest = pcm_signature(context, source, fmt, info)
    codec = "flac" if target == "flac" else "pcm_s16le"
    write_media(
        context,
        source,
        fmt,
        output,
        target,
        [
            "-map",
            "0:a:0",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-c:a",
            codec,
            "-sample_fmt",
            "s16",
        ],
    )
    try:
        encoded = inspect_audio(context, output, target)
        verified = pcm_signature(context, output, target, encoded)
    except ToolError as exc:
        if exc.code in ("invalid_file", "unsupported_format"):
            raise ToolError(
                "invalid_output",
                "The exported recording could not be reopened and verified.",
            ) from exc
        raise
    if (encoded.rate, encoded.channels) != (info.rate, info.channels) or verified != (
        samples,
        digest,
    ):
        raise ToolError(
            "invalid_output",
            "The export did not preserve every source sample and its channel.",
        )
    return Product(
        {
            "source_format": fmt,
            "target_format": target,
            "profile": "flac-s16" if target == "flac" else "wav-pcm-s16le",
            "codec": codec,
            "sample_rate_hz": info.rate,
            "channels": info.channels,
            "bits_per_sample": 16,
            "samples_per_channel": samples,
            "duration_ms": samples * 1000 / info.rate,
            "decoded_bytes": samples * info.channels * 2,
            "pcm_sha256": digest,
        },
        "FFmpeg",
        context.versions["ffmpeg"],
    )
