import struct
import subprocess
import wave

import pytest
from conftest import invoke

from a_toolbox.contracts import ToolError


def test_high_rate_pcm_export(service):
    source = service.workspace.root / "high-rate.wav"
    with wave.open(str(source), "wb") as wav:
        wav.setparams((1, 2, 96000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x01\x00" * 96000)
    result = invoke(service, "audio_trim", path=source.name, start_ms=250, end_ms=500)
    assert result["properties"]["sample_rate_hz"] == 96000
    assert result["properties"]["samples_per_channel"] == 24000
    decoded = subprocess.check_output(
        [
            service.registry.engines["ffmpeg"],
            "-v",
            "error",
            "-i",
            str(service.workspace.root / result["output"]["path"]),
            "-f",
            "s16le",
            "-",
        ]
    )
    assert decoded == b"\x01\x00" * 24000


@pytest.mark.parametrize("name", ["interview.wav", "interview.mp3"])
def test_sample_accurate_excerpt(service, name):
    r = invoke(service, "audio_trim", path=name, start_ms=5000, end_ms=15000)
    with wave.open(str(service.workspace.root / r["output"]["path"]), "rb") as f:
        assert (
            f.getframerate(),
            f.getnchannels(),
            f.getsampwidth(),
            f.getnframes(),
        ) == (48000, 1, 2, 480000)
        samples = f.readframes(f.getnframes())
    if name.endswith(".wav"):
        assert samples[: 96000 * 2] == bytes(96000 * 2)
        assert struct.unpack_from("<h", samples, 96000 * 2)[0] == 12000
    else:
        ref = subprocess.check_output(
            [
                service.registry.engines["ffmpeg"],
                "-v",
                "error",
                "-i",
                str(service.workspace.root / name),
                "-f",
                "s16le",
                "-",
            ]
        )
        assert samples == ref[240000 * 2 : 720000 * 2]


@pytest.mark.parametrize("start,end", [(6000, 5000), (100, 100), (15000, 17000)])
def test_invalid_interval(service, start, end):
    with pytest.raises(ToolError) as err:
        invoke(service, "audio_trim", path="interview.wav", start_ms=start, end_ms=end)
    assert err.value.code == "invalid_range"
