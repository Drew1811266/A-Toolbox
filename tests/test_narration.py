import hashlib
import json
import shutil
import sys
import wave
from array import array
from dataclasses import replace

import pytest
from conftest import ROOT, invoke, read_srt, require

from a_toolbox import models
from a_toolbox.contracts import ToolError
from a_toolbox.registry import Registry
from a_toolbox.runtime import Runtime

TOOL = "text_to_speech"
NOTICE = ROOT / "tests/fixtures/narration/notice.txt"


def test_both_presets_produce_distinct_verified_audio(service):
    path = service.workspace.root / NOTICE.name
    shutil.copyfile(NOTICE, path)
    digests = set()
    for arguments, voice in [({}, "heart"), ({"voice": "michael"}, "michael")]:
        result = invoke(service, TOOL, path=path.name, **arguments)
        props = result["properties"]
        assert props["voice"] == voice and props["language"] == "en"
        assert props["model_revision"] == models.NARRATION_REVISION
        assert props["model_sha256"] == models.PACKS[props["model"]].sha256
        assert result["engine"]["name"] == "ONNX Runtime"
        assert result["output"]["mime_type"] == "audio/wav"
        with wave.open(str(service.workspace.root / result["output"]["path"])) as audio:
            assert (
                audio.getparams()[:3]
                == (props["channels"], 2, props["sample_rate_hz"])
                == (1, 2, 24000)
            )
            assert audio.getnframes() == props["samples_per_channel"]
            assert props["duration_ms"] == audio.getnframes() * 1000 / 24000
            assert 5000 < props["duration_ms"] < 17000
            raw = audio.readframes(audio.getnframes())
            samples = array("h", raw)
            if sys.byteorder != "little":
                samples.byteswap()
            assert 2000 < max(map(abs, samples)) < 32767
            digests.add(hashlib.sha256(raw).digest())
    assert len(digests) == 2 and path.read_bytes() == NOTICE.read_bytes()


def test_long_script_reaches_the_last_sentence(service):
    require(service, TOOL)
    require(service, "media_generate_subtitles")
    cases = json.loads(NOTICE.with_name("scripts.json").read_text(encoding="utf-8"))
    passage = next(case["text"] for case in cases if case["id"] == "long")
    # One paragraph long enough to cross the model's 510-token window.
    source = service.workspace.root / "long.txt"
    source.write_text(
        f"{passage} {passage} Look for the silver lantern.", encoding="utf-8"
    )
    narration = invoke(service, TOOL, path=source.name)
    subtitles = invoke(
        service, "media_generate_subtitles", path=narration["output"]["path"]
    )
    cues = read_srt(source.parent / subtitles["output"]["path"])
    spoken = " ".join(words.lower() for _, _, words in cues)
    assert spoken.count("old station") == 2 and spoken.endswith("silver lantern.")
    duration_ms = narration["properties"]["duration_ms"]
    assert duration_ms - 3500 <= cues[-1][0] < cues[-1][1] <= duration_ms


@pytest.mark.parametrize(
    "data,code",
    [
        (b"\xffhello", "invalid_file"),
        (b" \r\n\t", "invalid_file"),
        (b"...!!!", "invalid_file"),
        (b"script\0name", "invalid_file"),
        ("欢迎大家".encode(), "unsupported_format"),
        (b"a" * 2001, "size_limit"),
    ],
)
def test_invalid_scripts_do_not_publish(service, data, code):
    require(service, TOOL)
    path = service.workspace.root / "script.txt"
    path.write_bytes(data)
    with pytest.raises(ToolError) as error:
        invoke(service, TOOL, path=path.name)
    assert error.value.code == code and path.read_bytes() == data
    assert not list((path.parent / "exports").glob("*/*.wav"))


def test_invalid_voice_size_budget_and_changed_pack(service, monkeypatch):
    require(service, TOOL)
    path = service.workspace.root / "script.txt"
    path.write_text("Ready.", encoding="utf-8-sig")
    with pytest.raises(ToolError) as error:
        invoke(service, TOOL, path=path.name, voice="custom")
    assert error.value.code == "invalid_arguments"
    settings = replace(
        service.settings, limits=replace(service.settings.limits, max_output_bytes=128)
    )
    with pytest.raises(ToolError) as error:
        invoke(Runtime(settings, service.registry), TOOL, path=path.name)
    assert error.value.code == "size_limit"
    changed = path.with_suffix(".zip")
    changed.write_bytes(b"changed after discovery")
    monkeypatch.setattr(service.registry, "narration_model", changed)
    with pytest.raises(ToolError) as error:
        invoke(service, TOOL, path=path.name)
    assert (
        error.value.code == "dependency_unavailable"
        and "models install" in error.value.hint
    )
    assert not list((path.parent / "exports").glob("*/*.wav"))


def test_text_boundaries_and_english_forms(tmp_path):
    pytest.importorskip("numpy")
    from a_toolbox.providers.narration import (
        MAX_PHONEMES,
        normalize_text,
        phoneme_chunks,
        read_script,
    )

    path = tmp_path / "bom.txt"
    path.write_bytes(b"\xef\xbb\xbfDr. Patel\r\n\r\nNext line.")
    assert read_script(path) == "Dr. Patel\n\nNext line."
    assert (
        normalize_text("Dr. Chen paid $1.01 at 9:05.")
        == "Doctor Chen paid 1 dollar and 1 cent at 9 oh 5."
    )
    assert (
        normalize_text("12,345 and 1.03 at 12:00")
        == "12345 and 1 point 0 3 at 12 o'clock"
    )
    assert normalize_text("$0.01 or $0.125") == "1 cent or 0 point 1 2 5 dollars"
    phones = ("the first phrase. " * 40 + "last phrase").strip()
    chunks = list(phoneme_chunks(phones))
    assert len(chunks) > 1 and max(map(len, chunks)) <= MAX_PHONEMES
    assert " ".join(chunks) == phones
    assert list(phoneme_chunks("a" * MAX_PHONEMES + " b")) == ["a" * MAX_PHONEMES, "b"]
    with pytest.raises(ToolError, match="single word"):
        list(phoneme_chunks("a" * (MAX_PHONEMES + 1)))


def test_silent_or_corrupt_synthesis_is_rejected(tmp_path):
    np = pytest.importorskip("numpy")
    from a_toolbox.providers.narration import write_wave

    target = tmp_path / "result.wav"
    for chunks in [[], [np.zeros(20)], [[float("nan")]], [np.zeros((2, 10))]]:
        with pytest.raises(ToolError) as error:
            write_wave(target, chunks, 24000, 4096)
        assert error.value.code == "invalid_output" and not target.exists()


def test_unusable_native_phonemizer_only_hides_narration(
    settings, registry, monkeypatch, tmp_path
):
    (tmp_path / "espeakng_loader.py").write_text(
        'raise ImportError("native speech library unavailable")'
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    media = Registry(replace(settings, enabled=frozenset({"media"})))
    assert set(media.ready) == {
        n for n, row in registry.ready.items() if row.provider.id == "media"
    } - {TOOL}
    if TOOL in registry.ready:
        assert "narration extra" in next(
            row.hint for row in media.rows if row.task.name == TOOL
        )
