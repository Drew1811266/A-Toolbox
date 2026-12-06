"""Qualify the eight conversion routes through MCP. Run from the repository root."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import tomllib
import wave
from contextlib import suppress
from datetime import timedelta
from pathlib import Path

import psutil
from bench_format_conversion import document_structure, pcm, video_signature
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageChops, ImageOps, ImageStat
from pypdf import PdfReader

from a_toolbox.config import Settings
from a_toolbox.workspace import STAGING

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
PAIRS = {
    "image_convert": {("jpeg", "png"), ("png", "jpeg")},
    "audio_convert": {("wav", "flac"), ("flac", "wav")},
    "video_convert": {("mp4", "mov"), ("mov", "mp4")},
    "document_convert": {("odt", "docx"), ("docx", "odt")},
}


def large_inputs(folder):
    image = Image.linear_gradient("L").resize((7900, 5000))
    image.save(folder / "large.png")
    block = bytes(range(256)) * 4096
    with wave.open(str(folder / "large.wav"), "wb") as wav:
        wav.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        for _ in range(125):
            wav.writeframesraw(block)
    # A legal top-level free box reserves space for later editing. Exercise the
    # input byte limit independently of decoded size, duration and output size.
    padded = folder / "padded.mp4"
    shutil.copyfile(FIXTURES / "spoken/briefing.mp4", padded)
    input_bytes = 255 * 1024 * 1024
    with padded.open("r+b") as movie:
        padding_bytes = input_bytes - movie.seek(0, os.SEEK_END)
        movie.write(padding_bytes.to_bytes(4, "big") + b"free")
        movie.truncate(input_bytes)


async def timed_call(client, workspace, tool, arguments, iteration):
    parent = psutil.Process()
    peak = 0

    async def measure():
        nonlocal peak
        while True:
            total = 0
            for child in parent.children(recursive=True):
                with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                    total += child.memory_info().rss
            peak = max(peak, total)
            await asyncio.sleep(0.04)

    monitor = asyncio.create_task(measure())
    start = time.perf_counter()
    try:
        reply = await client.call_tool(tool, arguments)
        assert not reply.isError, reply.content
    finally:
        monitor.cancel()
        with suppress(asyncio.CancelledError):
            await monitor
    result = reply.structuredContent
    assert result == json.loads(reply.content[0].text)
    path = workspace / result["output"]["path"]
    assert path.resolve().is_relative_to(workspace / "exports")
    assert path.stat().st_size == result["output"]["bytes"] > 0
    print(
        json.dumps(
            {
                "operation": tool,
                "input": arguments["path"],
                "target": arguments.get("target_format"),
                "iteration": iteration,
                "seconds": round(time.perf_counter() - start, 3),
                "peak_tree_mib": round(peak / 2**20, 1),
                "input_bytes": (workspace / arguments["path"]).stat().st_size,
                "output_bytes": path.stat().st_size,
                "engine": result["engine"],
            }
        ),
        flush=True,
    )
    return result


def server_params(workspace, config, installed):
    if installed:
        command, args = sys.executable, ["-m", "a_toolbox", "serve"]
    else:
        server = tomllib.loads((ROOT / ".codex/config.toml").read_text())[
            "mcp_servers"
        ]["a_toolbox"]
        command, args = server["command"], list(server["args"])
    args += ["--workspace", str(workspace)]
    if config.exists():
        args += ["--config", str(config)]
    return StdioServerParameters(
        command=command, args=args, cwd=str(ROOT), env={**os.environ, "UV_OFFLINE": "1"}
    )


async def limited_installation(workspace, options):
    config = workspace / "minimal.toml"
    providers = ["image", "media", "documents"]
    if options.with_v1:
        providers.append("text_stats")
    config.write_text(
        f"enabled = {json.dumps(providers)}\n[models]\ndirectory = 'empty-model-cache'\n[engines]\n"
        "ffmpeg = 'missing-ffmpeg'\nffprobe = 'missing-ffprobe'\nsoffice = 'missing-writer'\nwhisper-cli = 'missing-whisper'\n",
        encoding="utf-8",
    )
    params = server_params(workspace, config, options.installed)
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        assert {"toolbox_status", "image_convert", "image_resize"} <= names
        status = (await client.call_tool("toolbox_status", {})).structuredContent
        inventory = {row["id"]: row for row in status["tasks"]}
        for name in ("audio_convert", "video_convert", "document_convert"):
            assert name not in names
            routes = inventory[name]["routes"]
            assert {(r["source"], r["target"]) for r in routes} == PAIRS[name]
            assert all(r["state"] == "Needs setup" and r["hint"] for r in routes)
        if options.with_v1:
            sample = workspace / "note.txt"
            data = "JPEG → PNG\n日本語 한국어\n"
            sample.write_bytes(data.encode("utf-8"))
            tool = next(
                t for t in (await client.list_tools()).tools if t.name == "text_count"
            )
            assert set(tool.inputSchema["properties"]) == {"path"} and tool.inputSchema[
                "required"
            ] == ["path"]
            result = await client.call_tool("text_count", {"path": sample.name})
            assert not result.isError, result.content
            output = result.structuredContent["output"]
            assert output["mime_type"] == "application/json"
            assert json.loads((workspace / output["path"]).read_bytes()) == {
                "characters": len(data),
                "lines": 2,
            }
            assert sample.read_bytes() == data.encode("utf-8")
    print(
        json.dumps(
            {
                "missing_native_engines": "passed",
                "independent_v1_wheel": "passed" if options.with_v1 else "omitted",
            }
        ),
        flush=True,
    )


async def qualify(workspace, options):
    for filename in (
        "portrait.jpg",
        "alpha.png",
        "interview.wav",
        "brief.docx",
        "brief.odt",
    ):
        shutil.copyfile(FIXTURES / "assets" / filename, workspace / filename)
    shutil.copyfile(FIXTURES / "spoken/briefing.mp4", workspace / "briefing.mp4")
    if options.near_limits:
        large_inputs(workspace)

    def hashes():
        result = {}
        for path in workspace.iterdir():
            if path.is_file():
                with path.open("rb") as stream:
                    result[path.name] = hashlib.file_digest(
                        stream, "sha256"
                    ).hexdigest()
        return result

    config = ROOT / ".a-toolbox.local.toml"
    settings = Settings.load(ROOT, config if config.exists() else None)
    params = server_params(workspace, config, options.installed)
    original = hashes()
    start = time.perf_counter()
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(
            reader, writer, read_timeout_seconds=timedelta(seconds=160)
        ) as client,
    ):
        await client.initialize()
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        status = (await client.call_tool("toolbox_status", {})).structuredContent
        print(
            json.dumps(
                {
                    "discovery_seconds": round(time.perf_counter() - start, 3),
                    "ready_exports": len(tools) - 1,
                }
            ),
            flush=True,
        )
        inventory = {row["id"]: row for row in status["tasks"]}
        for name, pairs in PAIRS.items():
            assert name in tools, f"{name} is missing: {inventory.get(name)}"
            routes = inventory[name]["routes"]
            assert {(r["source"], r["target"]) for r in routes} == pairs
            assert all(r["state"] == "Ready" for r in routes)
            assert set(
                tools[name].inputSchema["properties"]["target_format"]["enum"]
            ) == {t for _, t in pairs}

        async def export(tool, src, target=None, **extra):
            arguments = {"path": src, **extra}
            outputs = set()
            if target:
                arguments["target_format"] = target
            for i in range(1, options.repeats + 1):
                result = await timed_call(client, workspace, tool, arguments, i)
                assert result["operation"] == tool and result["source"]["path"] == src
                output = result["output"]
                assert output["path"] not in outputs
                outputs.add(output["path"])
                if target:
                    ext = Path(src).suffix.removeprefix(".").lower()
                    route = next(
                        r
                        for r in inventory[tool]["routes"]
                        if ext in r["extensions"] and r["target"] == target
                    )
                    assert result["properties"]["source_format"] == route["source"]
                    assert result["properties"]["target_format"] == target
                    assert Path(output["path"]).suffix == "." + route["suffix"]
                    assert output["mime_type"] == route["mime_type"]
            return result["output"]["path"]

        rejected = await client.call_tool(
            "image_convert", {"path": "alpha.png", "target_format": "jpeg"}
        )
        assert (
            rejected.isError
            and rejected.structuredContent["error"]["code"] == "invalid_arguments"
        )
        exports = workspace / "exports"
        assert not any(p for p in exports.glob("*") if p.name != STAGING)
        assert not any(p.is_dir() for p in (exports / STAGING).glob("*"))

        png = await export("image_convert", "portrait.jpg", "png")
        with (
            Image.open(workspace / png) as out,
            Image.open(workspace / "portrait.jpg") as source,
        ):
            assert (
                out.size == (3000, 4000)
                and out.tobytes() == ImageOps.exif_transpose(source).tobytes()
            )
        resized = await export("image_resize", png, max_edge_px=320)
        with Image.open(workspace / resized) as out:
            assert out.size == (240, 320)
        jpeg = await export("image_convert", "alpha.png", "jpeg", background="#ffffff")
        with (
            Image.open(workspace / "alpha.png") as src,
            Image.open(workspace / jpeg) as out,
        ):
            matte = Image.new("RGB", src.size, "white")
            matte.paste(src, mask=src.getchannel("A"))
            assert max(ImageStat.Stat(ImageChops.difference(out, matte)).mean) <= 2
        flac = await export("audio_convert", "interview.wav", "flac")
        wav = await export("audio_convert", flac, "wav")
        assert pcm(workspace / wav) == pcm(workspace / "interview.wav")
        trimmed = await export("audio_trim", wav, start_ms=0, end_ms=100)
        assert pcm(workspace / trimmed)[0][3] == 4800
        mov = await export("video_convert", "briefing.mp4", "mov")
        mp4 = await export("video_convert", mov, "mp4")
        engines = [settings.executable(name) for name in ("ffmpeg", "ffprobe")]
        baseline = video_signature(workspace / "briefing.mp4", *engines)
        for path in (mov, mp4):
            assert video_signature(workspace / path, *engines) == baseline
        frame = await export("video_frame", mp4, time_ms=0)
        with Image.open(workspace / frame) as out:
            assert out.format == "PNG" and out.size == (240, 136)
        for first, target in (("docx", "odt"), ("odt", "docx")):
            editable = await export("document_convert", "brief." + first, target)
            document_structure(workspace / editable)
            pdf = await export("document_to_pdf", editable)
            with (workspace / pdf).open("rb") as stream:
                pages = PdfReader(stream).pages
                assert (
                    len(pages) == 2
                    and all(
                        s in pages[0].extract_text()
                        for s in ("A-Toolbox fixture brief", "Asset", "Interview")
                    )
                    and len(pages[0].images) > 0
                    and "Second page marker" in pages[1].extract_text()
                )
        if options.near_limits:
            large_jpeg = await export("image_convert", "large.png", "jpeg")
            with Image.open(workspace / large_jpeg) as out:
                assert out.size == (7900, 5000)
            large_flac = await export("audio_convert", "large.wav", "flac")
            large_wav = await export("audio_convert", large_flac, "wav")
            assert pcm(workspace / large_wav) == pcm(workspace / "large.wav")
            padded_mov = await export("video_convert", "padded.mp4", "mov")
            assert video_signature(workspace / padded_mov, *engines) == baseline
    assert original == hashes(), "A source changed"
    await limited_installation(workspace, options)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--installed", action="store_true", help="use the current Python installation"
    )
    parser.add_argument(
        "--near-limits",
        action="store_true",
        help="also qualify a 39.5 MP image, 125 MiB of PCM and a 255 MiB padded MP4",
    )
    parser.add_argument("--repeats", type=int, choices=(1, 2), default=1)
    parser.add_argument(
        "--with-v1",
        action="store_true",
        help="also exercise the separately installed text-stats wheel",
    )
    with tempfile.TemporaryDirectory(prefix="at-format-") as folder:
        asyncio.run(qualify(Path(folder).resolve(), parser.parse_args()))
