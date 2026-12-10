import subprocess
import wave
from pathlib import Path

from conftest import invoke, read_srt, require


def test_thirty_minute_timeline_reopens_each_spoken_passage(service):
    require(service, "media_generate_subtitles")
    source = Path(__file__).parent / "fixtures/spoken/briefing.mp4"
    rate = 16000
    pcm = subprocess.check_output(
        [
            service.registry.engines["ffmpeg"],
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-ar",
            str(rate),
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        timeout=30,
    )
    root = service.workspace.root
    timeline = bytearray(2 * rate * 1800)
    starts = (3, 117, 1788)
    for start in starts:
        offset = start * rate * 2
        timeline[offset : offset + len(pcm)] = pcm
    with wave.open(str(root / "long.wav"), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", ""))
        wav.writeframes(timeline)
    result = invoke(service, "media_generate_subtitles", path="long.wav")
    assert result["properties"]["duration_ms"] == 1800000
    cues = read_srt(root / result["output"]["path"])
    for start in starts:
        text = " ".join(
            line
            for begin, end, line in cues
            if end >= start * 1000 and begin < (start + 12) * 1000
        )
        assert "country" in text.lower()
    assert all(
        any(start * 1000 - 500 <= begin <= (start + 12) * 1000 for start in starts)
        for begin, _, _ in cues
    )
