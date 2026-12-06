import hashlib
import json
import shutil
import struct
import subprocess
from dataclasses import replace
from fractions import Fraction
from itertools import pairwise

import pytest
from bench_format_conversion import SPOKEN, video_signature
from conftest import invoke, require

from a_toolbox.contracts import ToolError
from a_toolbox.runtime import Runtime


def media_command(service, engine, *options):
    return subprocess.check_output(
        [service.registry.engines[engine], "-v", "error", *options],
        stdin=subprocess.DEVNULL,
        timeout=30,
    )


def metadata(service, path):
    return json.loads(
        media_command(
            service, "ffprobe", "-show_streams", "-show_format", "-of", "json", path
        )
    )


def reference_edit_bounds(path):
    # The reference uses version-zero movie/track headers and edits. Read their
    # playback durations independently of ffprobe's packet-based duration.
    def children(data):
        offset = 0
        while offset < len(data):
            length, kind = struct.unpack_from(">I4s", data, offset)
            assert length >= 8
            yield kind, data[offset + 8 : offset + length]
            offset += length

    movie = next(body for name, body in children(path.read_bytes()) if name == b"moov")
    atoms = list(children(movie))
    mvhd = next(body for name, body in atoms if name == b"mvhd")
    scale = struct.unpack_from(">I", mvhd, 12)[0]
    audio = [data for kind, data in atoms if kind == b"trak"][1]
    track = dict(children(audio))
    track_duration = struct.unpack_from(">I", track[b"tkhd"], 20)[0]
    edits = dict(children(track[b"edts"]))[b"elst"]
    assert len(edits) == 32 and edits[0] == 0
    empty, offset = struct.unpack_from(">Ii", edits, 8)
    duration, first = struct.unpack_from(">Ii", edits, 20)
    assert offset == -1 and first == 0
    return tuple(Fraction(n, scale) for n in (track_duration, empty, duration))


def replace_box(data, route, change):
    offset = 0
    while offset < len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        assert length >= 8
        end = offset + length
        if kind == route[0]:
            body = data[offset + 8 : end]
            body = (
                replace_box(body, route[1:], change) if len(route) > 1 else change(body)
            )
            if body is not None:
                return (
                    data[:offset]
                    + struct.pack(">I4s", len(body) + 8, kind)
                    + body
                    + data[end:]
                )
        offset = end
    return None


@pytest.mark.parametrize("control", ["extended-language", "balance", "graphics-mode"])
def test_refuses_playback_controls_the_muxer_would_discard(service, control):
    require(service, "video_convert")
    root = service.workspace.root
    source = root / "control.mov"
    media_command(
        service,
        "ffmpeg",
        "-i",
        SPOKEN / "briefing.mp4",
        "-map",
        "0",
        "-c",
        "copy",
        "-metadata:s:v:0",
        "language=eng",
        source,
    )
    original = source.read_bytes()
    # FFmpeg places moov after mdat here, so extending the language metadata
    # keeps all media sample offsets valid.
    assert original.index(b"mdat") < original.index(b"moov")
    route = [b"moov", b"trak", b"mdia"]
    if control == "extended-language":
        language = b"\0\0\0\0en-GB\0"
        changed = replace_box(
            original,
            route,
            lambda body: (
                body + struct.pack(">I4s", len(language) + 8, b"elng") + language
            ),
        )
    elif control == "balance":
        changed = replace_box(
            original,
            [*route, b"minf", b"smhd"],
            lambda body: body[:4] + struct.pack(">h", -128) + body[6:],
        )
    else:
        changed = replace_box(
            original,
            [*route, b"minf", b"vmhd"],
            lambda body: body[:4] + struct.pack(">4H", 32, 65535, 0, 0),
        )
    assert changed is not None
    source.write_bytes(changed)
    with pytest.raises(ToolError) as caught:
        invoke(service, "video_convert", path=source.name, target_format="mp4")
    assert caught.value.code == "unsupported_format"
    assert source.read_bytes() == changed
    assert not list((root / "exports").glob("[0-9a-f]*"))


@pytest.mark.parametrize("timing", ["fragmented", "zero-movie", "unknown-track"])
def test_does_not_copy_placeholder_duration_into_a_finished_movie(service, timing):
    require(service, "video_convert")
    root = service.workspace.root
    source = root / "placeholders.mp4"
    options = (
        ["-movflags", "+empty_moov+frag_keyframe+default_base_moof"]
        if timing == "fragmented"
        else []
    )
    media_command(
        service,
        "ffmpeg",
        "-i",
        root / "numbered.mp4",
        "-map",
        "0:v",
        "-c",
        "copy",
        *options,
        source,
    )
    if timing != "fragmented":
        if timing == "zero-movie":
            data = replace_box(
                source.read_bytes(),
                [b"moov", b"mvhd"],
                lambda body: body[:16] + bytes(4) + body[20:],
            )
        else:
            data = replace_box(
                source.read_bytes(),
                [b"moov", b"trak", b"tkhd"],
                lambda body: body[:20] + b"\xff" * 4 + body[24:],
            )
        assert data is not None
        source.write_bytes(data)
    with pytest.raises(ToolError) as caught:
        invoke(service, "video_convert", path=source.name, target_format="mov")
    assert caught.value.code == "unsupported_format"
    assert not list((root / "exports").glob("[0-9a-f]*"))


@pytest.mark.parametrize(
    "layout,bitmap",
    [(101, 0), (103, 0), (104, 0), (1, 3)],
    ids=["stereo", "matrix-stereo", "mid-side", "channel-bitmap"],
)
def test_quicktime_channel_assignments_survive_or_are_refused(service, layout, bitmap):
    require(service, "video_convert")
    root = service.workspace.root
    source = root / "stereo.mov"
    media_command(
        service,
        "ffmpeg",
        "-i",
        SPOKEN / "briefing.mp4",
        "-map",
        "0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-ac",
        "2",
        source,
    )
    data = source.read_bytes()
    original = b"chan" + struct.pack(">IIII", 0, (101 << 16) | 2, 0, 0)
    assert data.count(original) == 1
    channels = 0 if bitmap else 2
    replacement = b"chan" + struct.pack(
        ">IIII", 0, (layout << 16) | channels, bitmap, 0
    )
    source.write_bytes(data.replace(original, replacement, 1))
    if layout == 101:
        answer = invoke(service, "video_convert", path=source.name, target_format="mp4")
        output = root / answer["output"]["path"]
        engines = [service.registry.engines[name] for name in ("ffmpeg", "ffprobe")]
        assert video_signature(output, *engines) == video_signature(source, *engines)
        assert metadata(service, output)["streams"][1]["channel_layout"] == "stereo"
    else:
        with pytest.raises(ToolError) as caught:
            invoke(service, "video_convert", path=source.name, target_format="mp4")
        assert caught.value.code == "unsupported_format"
        assert not list((root / "exports").glob("[0-9a-f]*"))


def test_preserves_the_audio_edit_that_ends_inside_the_final_aac_packet(service):
    require(service, "video_convert")
    root = service.workspace.root
    shutil.copyfile(SPOKEN / "briefing.mp4", root / "clip.mp4")
    path = "clip.mp4"
    expected = (Fraction(49, 4), Fraction(593, 500), Fraction(1383, 125))
    assert reference_edit_bounds(root / path) == expected
    for target in ("mov", "mp4"):
        answer = invoke(service, "video_convert", path=path, target_format=target)
        path = answer["output"]["path"]
        assert reference_edit_bounds(root / path) == expected


@pytest.mark.parametrize("fixture", ["delayed", "vfr", "tagged", "priming"])
def test_rewrap_preserves_decoded_media_and_every_packet_time(service, fixture):
    assert any(row.task.name == "video_convert" for row in service.registry.rows)
    require(service, "video_convert")
    root = service.workspace.root
    src = root / "reference.mp4"
    if fixture == "tagged":
        media_command(
            service,
            "ffmpeg",
            "-display_rotation:v:0",
            "90",
            "-i",
            SPOKEN / "briefing.mp4",
            "-map",
            "0",
            "-c",
            "copy",
            "-metadata:s:v:0",
            "language=fra",
            "-metadata:s:a:0",
            "language=eng",
            "-aspect",
            "4:3",
            src,
        )
    elif fixture == "priming":
        media_command(
            service,
            "ffmpeg",
            "-i",
            root / "numbered.mp4",
            "-i",
            root / "interview.wav",
            "-t",
            "0.3",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            src,
        )
    else:
        shutil.copyfile(
            SPOKEN / "briefing.mp4" if fixture == "delayed" else root / "variable.mp4",
            src,
        )
    original = hashlib.sha256(src.read_bytes()).digest()
    engines = [service.registry.engines[n] for n in ("ffmpeg", "ffprobe")]
    reference = video_signature(src, *engines)
    if fixture == "delayed":
        assert len(reference["audio"][1]) == 173 and reference["audio"][1][0][
            0
        ] == Fraction(593, 500)
        assert len(reference["video"][1]) == 168
    elif fixture == "vfr":
        assert set(reference) == {"video"}
        points = sorted(p[0] for p in reference["video"][1])
        assert len({b - a for a, b in pairwise(points)}) > 1
    elif fixture == "priming":
        assert reference["audio"][1][0][0] < 0
    path = src.name
    for fmt, target, mime in (
        ("mp4", "mov", "video/quicktime"),
        ("mov", "mp4", "video/mp4"),
    ):
        result = invoke(service, "video_convert", path=path, target_format=target)
        path = result["output"]["path"]
        assert (
            result["engine"]["name"] == "FFmpeg"
            and result["output"]["mime_type"] == mime
        )
        props = result["properties"]
        assert (props["source_format"], props["target_format"], props["profile"]) == (
            fmt,
            target,
            "h264-aac-copy",
        )
        assert props["video_codec"] == "h264" and props["audio_codec"] == (
            "aac" if "audio" in reference else None
        )
        assert video_signature(root / path, *engines) == reference
        if fixture == "tagged":
            video, audio = metadata(service, root / path)["streams"]
            assert (
                video["tags"]["language"] == "fra"
                and audio["tags"]["language"] == "eng"
            )
            assert (
                video["side_data_list"][0]["rotation"] == 90
                and video["display_aspect_ratio"] == "4:3"
            )
    assert hashlib.sha256(src.read_bytes()).digest() == original


@pytest.mark.parametrize(
    "profile",
    [
        "video-codec",
        "audio-codec",
        "extra-track",
        "chapters",
        "rotation",
        "hdr",
        "quicktime-gamma",
        "renamed-mov",
        "renamed-mp4",
        "renamed-wav",
        "unrepresentable-language",
    ],
)
def test_refuses_unqualified_video_and_unrepresentable_playback_metadata(
    service, profile
):
    require(service, "video_convert")
    root = service.workspace.root
    src = root / (
        "test.mov" if profile in {"renamed-mp4", "quicktime-gamma"} else "test.mp4"
    )
    base = SPOKEN / "briefing.mp4"
    error = "unsupported_format"
    if profile == "renamed-mp4" or profile == "renamed-wav":
        shutil.copyfile(
            base if profile == "renamed-mp4" else root / "interview.wav", src
        )
        error = "invalid_file"
    else:
        inp = ["-i", base]
        out = ["-map", "0", "-c", "copy"]
        if profile == "video-codec":
            out += ["-c:v", "mpeg4", "-t", "0.3"]
        elif profile == "audio-codec":
            out += ["-c:a", "mp3", "-t", "1.6"]
        elif profile == "extra-track":
            out += ["-map", "0:a"]
        elif profile == "chapters":
            chapter = root / "chapters.txt"
            chapter.write_text(
                ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\ntitle=Opening\n",
                encoding="utf-8",
            )
            inp += ["-f", "ffmetadata", "-i", chapter]
            out += ["-map_chapters", "1"]
        elif profile == "rotation":
            inp = ["-display_rotation:v:0", "36", *inp]
        elif profile == "hdr":
            out += [
                "-bsf:v",
                "h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9",
            ]
        elif profile == "quicktime-gamma":
            out += ["-movflags", "+write_gama", "-mov_gamma", "2.2"]
        elif profile == "renamed-mov":
            out += ["-f", "mov"]
            error = "invalid_file"
        elif profile == "unrepresentable-language":
            out += ["-metadata:s:v:0", "language=qaa"]
        media_command(service, "ffmpeg", *inp, *out, src)
    with pytest.raises(ToolError) as caught:
        invoke(
            service,
            "video_convert",
            path=src.name,
            target_format="mp4" if src.suffix == ".mov" else "mov",
        )
    assert caught.value.code == error
    assert not list((root / "exports").glob("[0-9a-f]*"))


@pytest.mark.parametrize("limit", ["max_pixels", "max_output_bytes"])
def test_video_limits_apply_during_stream_copy(service, limit):
    require(service, "video_convert")
    limits = replace(service.settings.limits, **{limit: 512})
    bounded = Runtime(replace(service.settings, limits=limits), service.registry)
    with pytest.raises(ToolError) as caught:
        invoke(bounded, "video_convert", path="numbered.mp4", target_format="mov")
    assert caught.value.code == "size_limit"
