"""Exercise the optional YouTube importer through the installed CLI and MCP server."""

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image

from a_toolbox.config import Settings
from a_toolbox.workspace import STAGING

ROOT = Path(__file__).resolve().parents[1]
TRAILER = "HOfdboHvshg"
FEATURE = "YE7VzlLtp-4"


async def check(options, workspace):
    settings = Settings.load(ROOT, options.config)
    video_id = FEATURE if options.long_film else TRAILER
    watch = f"https://www.youtube.com/watch?v={video_id}"
    providers = ["image", "media", "download"]
    if options.with_v1:
        providers.append("text_stats")
    config = workspace / "operator.toml"
    engines = {
        key: path
        for key in ("ffmpeg", "ffprobe", "deno")
        if (path := settings.executable(key))
    }
    config.write_text(
        f"enabled = {json.dumps(providers)}\n[engines]\n"
        + "".join(f"{name} = {json.dumps(value)}\n" for name, value in engines.items())
        + "[limits]\n"
        + "".join(f"{key} = {value}\n" for key, value in vars(settings.limits).items()),
        encoding="utf-8",
    )
    env = {**os.environ, "UV_OFFLINE": "1", "PYTHONUTF8": "1"}
    cache_key = "LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME"
    env[cache_key] = str(workspace / "catalog-cache")
    args = ["--workspace", str(workspace), "--config", str(config)]
    catalog_output = await asyncio.to_thread(
        subprocess.check_output,
        [sys.executable, "-m", "a_toolbox", "tasks", "--no-open", *args],
        cwd=workspace,
        env=env,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    page_path = catalog_output.strip()
    page = Path(page_path).read_text(encoding="utf-8")
    assert 'data-operation="video_download"' in page
    assert all(
        f'lang="{code}"' in page for code in ("en", "zh-Hans", "es", "fr", "ja", "ko")
    )
    if options.installed:
        command, arguments, cwd = (
            sys.executable,
            ["-m", "a_toolbox", "serve"],
            workspace,
        )
    else:
        entry = tomllib.loads((ROOT / ".codex/config.toml").read_text())["mcp_servers"][
            "a_toolbox"
        ]
        command, arguments, cwd = entry["command"], entry["args"], ROOT
    params = StdioServerParameters(
        command=command, args=[*arguments, *args], cwd=str(cwd), env=env
    )
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        await client.initialize()
        tools = {t.name: t for t in (await client.list_tools()).tools}
        status = (await client.call_tool("toolbox_status", {})).structuredContent
        row = next(r for r in status["tasks"] if r["id"] == "video_download")
        assert "image_resize" in tools
        if options.with_v1:
            name = next(
                r["id"] for r in status["tasks"] if r["provider"] == "text_stats"
            )
            assert tools[name].outputSchema["properties"]["source"]["required"] == [
                "path"
            ]
            (workspace / "note.txt").write_text("one two", encoding="utf-8")
            result = await client.call_tool(name, {"path": "note.txt"})
            assert not result.isError and result.structuredContent["source"] == {
                "path": "note.txt"
            }
        print(
            json.dumps(
                {
                    "download_state": row["state"],
                    "hint": row["hint"],
                    "engines": status["engines"],
                }
            ),
            flush=True,
        )
        if options.expect_unavailable:
            assert (
                row["state"] == "Needs setup"
                and row["hint"]
                and "video_download" not in tools
            )
            return
        assert row["state"] == "Ready" and "video_download" in tools, row
        tool = tools["video_download"]
        assert tool.inputSchema["required"] == ["url"]
        assert tool.outputSchema["properties"]["source"]["required"] == ["url"]
        assert tools["video_frame"].outputSchema["properties"]["source"][
            "required"
        ] == ["path"]
        wrong = await client.call_tool(
            "video_download", {"url": "https://www.youtube.com/playlist?list=PLexample"}
        )
        assert wrong.isError
        if options.setup_only:
            return

        began = time.monotonic()
        reply = await client.call_tool(
            "video_download",
            {"url": f"https://youtu.be/{video_id}"},
            read_timeout_seconds=timedelta(
                seconds=settings.limits.timeout_seconds + 25
            ),
        )
        assert not reply.isError, reply.structuredContent
        result = reply.structuredContent
        assert (
            result["source"] == {"url": watch}
            and result["output"]["mime_type"] == "video/mp4"
        )
        video = workspace / result["output"]["path"]
        assert (
            video.name == f"youtube-{video_id}.mp4"
            and video.resolve().is_relative_to(workspace / "exports")
        )
        assert video.stat().st_size == result["output"]["bytes"] > 0
        with video.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        frame = await client.call_tool(
            "video_frame", {"path": result["output"]["path"], "time_ms": 1000}
        )
        assert not frame.isError, frame.structuredContent
        frame_path = frame.structuredContent["output"]["path"]
        with Image.open(workspace / frame_path) as picture:
            picture.load()
            assert picture.format == "PNG"
            dimensions = picture.size
        small = await client.call_tool(
            "image_resize", {"path": frame_path, "max_edge_px": 160}
        )
        assert not small.isError, small.structuredContent
        with Image.open(
            workspace / small.structuredContent["output"]["path"]
        ) as picture:
            picture.load()
            assert picture.format == "PNG" and max(picture.size) == 160
            thumbnail = picture.size
        with video.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
        assert not any(p.is_dir() for p in (workspace / "exports" / STAGING).iterdir())
        print(
            json.dumps(
                {
                    "video_id": video_id,
                    "bytes": video.stat().st_size,
                    "sha256": digest,
                    "properties": result["properties"],
                    "frame": dimensions,
                    "thumbnail": thumbnail,
                    "chain_seconds": round(time.monotonic() - began, 2),
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--long-film",
        action="store_true",
        help="Use the full Big Buck Bunny film in place of Blender's shorter Sintel trailer.",
    )
    cli.add_argument(
        "--installed",
        action="store_true",
        help="Launch the installed interpreter from an empty asset workspace.",
    )
    cli.add_argument(
        "--config",
        type=Path,
        help="Operator configuration supplying executable locations.",
    )
    cli.add_argument(
        "--setup-only",
        action="store_true",
        help="Check discovery, the local library and input validation offline.",
    )
    cli.add_argument(
        "--expect-unavailable",
        action="store_true",
        help="Check a minimal installation without the download prerequisites.",
    )
    cli.add_argument(
        "--with-v1",
        action="store_true",
        help="Also exercise the separately installed text-stats provider.",
    )
    with tempfile.TemporaryDirectory(prefix="a-toolbox-download-") as temp:
        asyncio.run(check(cli.parse_args(), Path(temp).resolve()))
