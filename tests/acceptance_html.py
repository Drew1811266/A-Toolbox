"""Render the example through a fresh MCP session and open the installed Task library."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from a_toolbox.config import Settings

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ("en", "zh-Hans", "es", "fr", "ja", "ko")


async def check_catalog(path, browser):
    from playwright.async_api import async_playwright

    async with async_playwright() as engine:
        app = await engine.chromium.launch(
            executable_path=browser, headless=True, chromium_sandbox=True
        )
        try:
            context = await app.new_context(offline=True)
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(path.as_uri())
            card = page.locator('[data-operation="html_render_video"]')
            titles = set()
            for code in LOCALES:
                if not await page.locator("#language").is_visible():
                    await page.locator("#settings summary").click()
                await page.select_option("#language", code)
                await page.fill("#task-search", "scene.htm")
                assert await card.is_visible()
                titles.add(await card.locator("summary").inner_text())
                await page.fill("#task-search", "MP4")
                assert await card.is_visible()
                assert await page.locator("html").get_attribute("lang") == code
            assert len(titles) == len(LOCALES) and not errors, errors
        finally:
            await app.close()


async def check(options, workspace):
    scene = workspace / "timing.html"
    shutil.copyfile(ROOT / "examples/html-animation/timing.html", scene)
    original = hashlib.sha256(scene.read_bytes()).digest()
    settings = Settings.load(ROOT, options.config)
    config = workspace / "operator.toml"
    engines = {
        name: binary
        for name in ("chromium", "ffmpeg", "ffprobe")
        if (binary := settings.executable(name))
    }
    if options.expect_unavailable:
        engines["chromium"] = str(workspace / "missing-browser")
    config.write_text(
        'enabled = ["html","media"]\n[engines]\n'
        + "".join(f"{k} = {json.dumps(v)}\n" for k, v in engines.items()),
        encoding="utf-8",
    )
    common = ["--workspace", str(workspace), "--config", str(config)]
    env = {**os.environ, "UV_OFFLINE": "1", "PYTHONUTF8": "1"}
    env["LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME"] = str(
        workspace / "cache"
    )
    if "PLAYWRIGHT_BROWSERS_PATH" not in env:
        if os.name == "nt" and "LOCALAPPDATA" in os.environ:
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(
                Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"
            )
        elif sys.platform.startswith("linux"):
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(
                Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
                / "ms-playwright"
            )
    catalog = Path(
        (
            await asyncio.to_thread(
                subprocess.check_output,
                [sys.executable, "-m", "a_toolbox", "tasks", "--no-open", *common],
                cwd=workspace,
                env=env,
                text=True,
                encoding="utf-8",
                timeout=90,
            )
        ).strip()
    )
    content = catalog.read_text(encoding="utf-8")
    assert 'data-operation="html_render_video"' in content
    assert all(f'lang="{code}"' in content for code in LOCALES)
    if options.catalog_browser:
        await check_catalog(catalog, str(options.catalog_browser))
    if options.installed:
        command, args, cwd = sys.executable, ["-m", "a_toolbox", "serve"], workspace
    else:
        entry = tomllib.loads((ROOT / ".codex/config.toml").read_text())["mcp_servers"][
            "a_toolbox"
        ]
        command, args, cwd = entry["command"], entry["args"], ROOT
    server = StdioServerParameters(
        command=command, args=[*args, *common], cwd=str(cwd), env=env
    )
    async with (
        stdio_client(server) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        await client.initialize()
        tools = {item.name: item for item in (await client.list_tools()).tools}
        status = (await client.call_tool("toolbox_status", {})).structuredContent
        row = next(r for r in status["tasks"] if r["id"] == "html_render_video")
        assert "video_frame" in tools
        if options.expect_unavailable:
            assert (
                row["state"] == "Needs setup" and row["hint"] and row["id"] not in tools
            ), row
            print(json.dumps({"state": row["state"], "hint": row["hint"]}))
            return
        assert row["state"] == "Ready", row
        assert tools[row["id"]].inputSchema["required"] == ["path", "duration_ms"]
        began = time.perf_counter()
        reply = await client.call_tool(
            row["id"], {"path": scene.name, "duration_ms": 3000}
        )
        assert not reply.isError, reply.structuredContent
        elapsed = time.perf_counter() - began
        result = reply.structuredContent
        assert result["source"] == {"path": scene.name}
        output = result["output"]
        assert output["mime_type"] == "video/mp4"
        video = workspace / output["path"]
        assert video.stat().st_size == output["bytes"] and video.name == "timing.mp4"
        props = result["properties"]
        assert (
            props["width_px"],
            props["height_px"],
            props["frame_count"],
            props["fps"],
        ) == (1280, 720, 90, 30)
        assert (
            props["duration_ms"] == 3000
            and props["video_codec"] == "h264"
            and props["audio_codec"] is None
        )
        middle = await client.call_tool(
            "video_frame", {"path": output["path"], "time_ms": 1500}
        )
        assert not middle.isError, middle.structuredContent
        assert middle.structuredContent["properties"]["actual_time_ms"] == 1500
        from PIL import Image

        with Image.open(
            workspace / middle.structuredContent["output"]["path"]
        ) as picture:
            for point, expected in [
                ((755, 304), (255, 186, 118)),
                ((596, 415), (115, 222, 213)),
                ((914, 526), (247, 159, 182)),
            ]:
                actual = picture.convert("RGB").getpixel(point)
                assert max(abs(a - b) for a, b in zip(actual, expected)) < 12, (
                    point,
                    actual,
                )
        bad = await client.call_tool(
            row["id"], {"path": scene.name, "duration_ms": 3000, "width": 1279}
        )
        assert (
            bad.isError
            and bad.structuredContent["error"]["code"] == "invalid_arguments"
        )
        assert hashlib.sha256(scene.read_bytes()).digest() == original
        assert not any(
            p.is_dir() for p in (workspace / "exports/.a-toolbox-staging").iterdir()
        )
        print(
            json.dumps(
                {
                    "render_seconds": round(elapsed, 2),
                    "bytes": output["bytes"],
                    "properties": props,
                    "engines": status["engines"],
                    "midpoint_ms": 1500,
                }
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--installed",
        action="store_true",
        help="Use the installed interpreter in the asset workspace.",
    )
    parser.add_argument(
        "--config", type=Path, help="Operator configuration supplying engine paths."
    )
    parser.add_argument(
        "--expect-unavailable",
        action="store_true",
        help="Check an installation with missing prerequisites.",
    )
    parser.add_argument(
        "--catalog-browser",
        type=Path,
        help="Also open and exercise the installed catalog in this Chromium.",
    )
    with tempfile.TemporaryDirectory(prefix="a-toolbox-html-") as temp:
        asyncio.run(check(parser.parse_args(), Path(temp).resolve()))
