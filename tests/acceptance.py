"""Exercise the project's Codex launch configuration against the checked-in fixtures."""

import asyncio
import hashlib
import json
import os
import sys
import time
import tomllib
import wave
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = "tests/fixtures/assets/"


async def main():
    declaration = tomllib.loads((ROOT / ".codex/config.toml").read_text())[
        "mcp_servers"
    ]["a_toolbox"]
    params = StdioServerParameters(
        command=declaration["command"],
        args=declaration["args"],
        cwd=str(ROOT),
        env={
            k: os.environ[k]
            for k in (
                "UV_OFFLINE",
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "NO_PROXY",
            )
            if k in os.environ
        },
    )
    manifest = json.loads((ROOT / "tests/fixtures/manifest.json").read_text())

    def check_sources():
        for name, expected in manifest.items():
            assert (
                hashlib.sha256((ROOT / FIXTURES / name).read_bytes()).hexdigest()
                == expected["sha256"]
            )

    check_sources()
    async with (
        stdio_client(params) as (rx, tx),
        ClientSession(rx, tx, read_timeout_seconds=timedelta(seconds=120)) as session,
    ):
        await session.initialize()
        tools = {t.name for t in (await session.list_tools()).tools}
        status = (await session.call_tool("toolbox_status", {})).structuredContent
        assert tools == {"toolbox_status"} | {
            t["id"] for t in status["tasks"] if t["state"] == "Ready"
        }

        async def call(name, **arguments):
            begin = time.monotonic()
            response = await session.call_tool(name, arguments)
            data = response.structuredContent
            assert not response.isError, response.content
            assert data == json.loads(response.content[0].text)
            path = ROOT / data["output"]["path"]
            assert path.stat().st_size == data["output"]["bytes"] > 0
            print(
                json.dumps(
                    {
                        "tool": name,
                        "arguments": arguments,
                        "seconds": round(time.monotonic() - begin, 2),
                        "result": data,
                    }
                ),
                flush=True,
            )
            return data

        image = await call(
            "image_resize", path=FIXTURES + "portrait.jpg", max_edge_px=1600
        )
        with Image.open(ROOT / image["output"]["path"]) as im:
            assert im.size == (1200, 1600)
        audio = await call(
            "audio_trim", path=FIXTURES + "interview.wav", start_ms=5000, end_ms=15000
        )
        with wave.open(str(ROOT / audio["output"]["path"]), "rb") as wav:
            assert (wav.getnframes(), wav.getframerate()) == (480000, 48000)
            assert wav.readframes(96000) == bytes(192000) and wav.readframes(1) == (
                12000
            ).to_bytes(2, "little")
        frame = await call("video_frame", path=FIXTURES + "numbered.mp4", time_ms=12000)
        intermediate = ROOT / frame["output"]["path"]
        before = hashlib.sha256(intermediate.read_bytes()).digest()
        resized = await call(
            "image_resize", path=frame["output"]["path"], max_edge_px=640
        )
        with Image.open(ROOT / resized["output"]["path"]) as im:
            assert im.size == (640, 360)
            assert (
                sum(
                    1 << bit
                    for bit in range(9)
                    if im.getpixel(((9 + 15 * bit) * 4, 220))[0] > 128
                )
                == 300
            )
        assert before == hashlib.sha256(intermediate.read_bytes()).digest()
        for ext in ("docx", "odt"):
            pdf = await call("document_to_pdf", path=FIXTURES + "brief." + ext)
            with (ROOT / pdf["output"]["path"]).open("rb") as stream:
                pages = PdfReader(stream).pages
                assert (
                    len(pages) == 2 and "Second page marker" in pages[1].extract_text()
                )
        spoken = "tests/fixtures/spoken/briefing.mp4"
        before_spoken = hashlib.sha256((ROOT / spoken).read_bytes()).digest()

        def available(name):
            if name in tools:
                return True
            hint = next(row["hint"] for row in status["tasks"] if row["id"] == name)
            if os.getenv("ATOOLBOX_REQUIRE_ALL"):
                raise AssertionError(f"{name}: {hint}")
            print(f"Skipping {name}: {hint}", file=sys.stderr)
            return False

        if available("video_detect_cuts"):
            cut_result = await call("video_detect_cuts", path=spoken)
            cuts = json.loads((ROOT / cut_result["output"]["path"]).read_bytes())[
                "cuts"
            ]
            assert [c["time_ms"] for c in cuts] == [4000, 8500]
            still = await call("video_frame", path=spoken, time_ms=cuts[0]["time_ms"])
            with Image.open(ROOT / still["output"]["path"]) as im:
                assert (
                    max(abs(a - b) for a, b in zip(im.getpixel((8, 8)), (250, 198, 70)))
                    <= 5
                )
        if available("media_generate_subtitles"):
            subs = await call("media_generate_subtitles", path=spoken)
            srt = (ROOT / subs["output"]["path"]).read_text(encoding="utf-8")
            assert "your country" in srt.lower()
            assert srt.count(" --> ") == subs["properties"]["cue_count"]
            assert 1100 <= subs["properties"]["first_cue_ms"] < 2200
        if available("image_remove_background"):
            mug = "tests/fixtures/matting/mug.jpg"
            mug_hash = hashlib.sha256((ROOT / mug).read_bytes()).digest()
            cut = await call("image_remove_background", path=mug)
            with Image.open(ROOT / cut["output"]["path"]) as im:
                assert im.mode == "RGBA" and im.size == (640, 512)
                assert (
                    im.getpixel((472, 231))[3] < 12 and im.getpixel((250, 210))[3] > 245
                )
                assert cut["properties"]["partial_alpha_pixels"] > 0
            smaller = await call(
                "image_resize", path=cut["output"]["path"], max_edge_px=320
            )
            with Image.open(ROOT / smaller["output"]["path"]) as im:
                assert im.size == (320, 256) and im.getpixel((236, 115))[3] < 16
            assert hashlib.sha256((ROOT / mug).read_bytes()).digest() == mug_hash
        if available("text_to_speech"):
            script = "tests/fixtures/narration/notice.txt"
            original = (ROOT / script).read_bytes()
            narration = await call("text_to_speech", path=script)
            props = narration["properties"]
            assert props["voice"] == "heart" and props["language"] == "en"
            wav_path = narration["output"]["path"]
            with wave.open(str(ROOT / wav_path)) as wav:
                assert wav.getparams()[:3] == (1, 2, 24000)
                assert props["samples_per_channel"] == wav.getnframes()
                assert 5000 < props["duration_ms"] == wav.getnframes() / 24 < 17000
            trimmed = await call("audio_trim", path=wav_path, start_ms=0, end_ms=1500)
            with wave.open(str(ROOT / trimmed["output"]["path"])) as wav:
                assert (wav.getnframes(), wav.getframerate()) == (36000, 24000)
            if "media_generate_subtitles" in tools:
                captions = await call("media_generate_subtitles", path=wav_path)
                transcript = (
                    (ROOT / captions["output"]["path"])
                    .read_text(encoding="utf-8")
                    .lower()
                )
                assert (
                    "export is ready" in transcript
                    and "workspace" in transcript.replace(" ", "")
                )
            assert (ROOT / script).read_bytes() == original
        assert before_spoken == hashlib.sha256((ROOT / spoken).read_bytes()).digest()
        check_sources()


if __name__ == "__main__":
    asyncio.run(main())
