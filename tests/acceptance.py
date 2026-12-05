"""Exercise the project's Codex launch configuration against the checked-in fixtures."""

import asyncio
import hashlib
import json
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
        command=declaration["command"], args=declaration["args"], cwd=str(ROOT)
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
        check_sources()


if __name__ == "__main__":
    asyncio.run(main())
