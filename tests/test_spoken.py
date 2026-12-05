import json
import re
import shutil
import subprocess
import wave

import pytest
from conftest import ROOT, invoke, require
from PIL import Image

from a_toolbox.contracts import ToolError

FIXTURES = ROOT / "tests/fixtures/spoken"


def asset(service, name):
    shutil.copyfile(FIXTURES / name, service.workspace.root / name)
    return name


@pytest.mark.parametrize(
    "name,frames,pts,times",
    [
        ("briefing.mp4", [48, 102], [49152, 104448], [4000, 8500]),
        ("vfr-cuts.mp4", [14, 32], [16016, 36036], [667.333333, 1501.5]),
        ("flash-pan.mp4", [], [], []),
    ],
)
def test_cut_list_and_frame_handoff(service, name, frames, pts, times):
    result = invoke(service, "video_detect_cuts", path=asset(service, name))
    root = service.workspace.root
    file = json.loads((root / result["output"]["path"]).read_bytes())
    assert result["output"]["mime_type"] == "application/json"
    assert file["schema_version"] == 1 and file["origin"] == "first_displayed_frame"
    assert file["time_base"] == ("1/24000" if name == "vfr-cuts.mp4" else "1/12288")
    assert [c["frame_index"] for c in file["cuts"]] == frames
    assert [c["pts"] for c in file["cuts"]] == pts
    assert [c["time_ms"] for c in file["cuts"]] == times
    assert result["properties"] == {
        "cut_count": len(frames),
        "first_cut_times_ms": times,
    }
    if name == "vfr-cuts.mp4":
        for t, expected, color in zip(
            times, [667.333333, 1501.5], [(250, 198, 70), (25, 124, 105)], strict=True
        ):
            frame = invoke(service, "video_frame", path=name, time_ms=t)
            assert frame["properties"]["actual_time_ms"] == expected
            with Image.open(root / frame["output"]["path"]) as im:
                assert max(abs(a - b) for a, b in zip(im.getpixel((8, 8)), color)) <= 5


def read_srt(path):
    def ms(parts):
        h, m, s, milli = map(int, parts)
        return ((h * 60 + m) * 60 + s) * 1000 + milli

    records = []
    for i, block in enumerate(
        path.read_text(encoding="utf-8").strip().split("\n\n"), 1
    ):
        index, line, words = block.split("\n")
        match = re.fullmatch(
            r"(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})", line
        )
        assert int(index) == i and match and words.strip()
        start, end = ms(match.groups()[:4]), ms(match.groups()[4:])
        assert end > start >= (records[-1][1] if records else 0)
        records.append((start, end, words))
    return records


def test_delayed_english_subtitles(service):
    path = asset(service, "briefing.mp4")
    result = invoke(service, "media_generate_subtitles", path=path, language="en")
    cues = read_srt(service.workspace.root / result["output"]["path"])
    props = result["properties"]
    assert result["output"]["mime_type"] == "application/x-subrip"
    assert (
        result["engine"]["name"] == "whisper.cpp" and len(props["model_sha256"]) == 64
    )
    assert props["cue_count"] == len(cues) and props["language"] == "en"
    assert 1100 <= cues[0][0] == props["first_cue_ms"] <= 2200
    assert 10500 < cues[-1][1] == props["last_cue_end_ms"] <= 12260
    assert "your country" in " ".join(c[2] for c in cues).lower()


@pytest.mark.parametrize("ext,codec", [("wav", "pcm_s16le"), ("mp3", "libmp3lame")])
def test_audio_only_subtitles(service, ext, codec):
    require(service, "media_generate_subtitles")
    output = service.workspace.root / ("speech." + ext)
    proc = subprocess.run(
        [
            service.registry.engines["ffmpeg"],
            "-v",
            "error",
            "-i",
            str(FIXTURES / "briefing.mp4"),
            "-vn",
            "-c:a",
            codec,
            "-ar",
            "16000",
            str(output),
        ],
        check=False,
        capture_output=True,
    )
    if proc.returncode and ext == "mp3" and b"Unknown encoder" in proc.stderr:
        pytest.skip("Creating the comparison MP3 requires an MP3 encoder.")
    proc.check_returncode()
    result = invoke(service, "media_generate_subtitles", path=output.name)
    cues = read_srt(service.workspace.root / result["output"]["path"])
    assert cues[0][0] < 1000
    assert "your country" in " ".join(c[2] for c in cues).lower()


def test_language_must_be_supported(service):
    with pytest.raises(ToolError) as error:
        invoke(service, "media_generate_subtitles", path="interview.wav", language="fr")
    assert error.value.code == "invalid_arguments"


def test_mp4_uses_first_compatible_audio_track(service):
    require(service, "media_generate_subtitles")
    path = service.workspace.root / "tracks.mp4"
    proc = subprocess.run(
        [
            service.registry.engines["ffmpeg"],
            "-v",
            "error",
            "-i",
            str(FIXTURES / "briefing.mp4"),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-map",
            "0:a:0",
            "-c:v",
            "copy",
            "-c:a:0",
            "alac",
            "-c:a:1",
            "copy",
            str(path),
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode and b"Unknown encoder" in proc.stderr:
        pytest.skip("Creating this MP4 requires an ALAC encoder.")
    proc.check_returncode()
    result = invoke(service, "media_generate_subtitles", path=path.name)
    assert (
        "your country"
        in (service.workspace.root / result["output"]["path"]).read_text().lower()
    )


def test_model_changed_after_discovery(service, monkeypatch, tmp_path):
    require(service, "media_generate_subtitles")
    damaged = tmp_path / "changed.bin"
    damaged.write_bytes(b"incomplete")
    monkeypatch.setattr(service.registry, "speech_model", damaged)
    with pytest.raises(ToolError) as error:
        invoke(service, "media_generate_subtitles", path="interview.wav")
    assert error.value.code == "dependency_unavailable"


@pytest.mark.parametrize(
    "kind,expected",
    [("silent", "no_speech"), ("no-track", "no_audio"), ("long", "size_limit")],
)
def test_unusable_audio_never_publishes(service, kind, expected):
    if kind == "no-track":
        name = asset(service, "flash-pan.mp4")
    else:
        name = "silence.wav"
        with wave.open(str(service.workspace.root / name), "wb") as stream:
            stream.setparams((1, 2, 8000, 0, "NONE", ""))
            stream.writeframes(bytes(16000 * (181 if kind == "long" else 1)))
    with pytest.raises(ToolError) as error:
        invoke(service, "media_generate_subtitles", path=name)
    assert error.value.code == expected
    assert not list((service.workspace.root / "exports").glob("*/**/*.srt"))
