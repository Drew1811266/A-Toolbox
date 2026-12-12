"""Exercise one permitted public video via the installed catalog and MCP server."""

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
from a_toolbox.video_urls import video_post
from a_toolbox.workspace import STAGING

ROOT = Path(__file__).resolve().parents[1]
TRAILER = "HOfdboHvshg"
FEATURE = "YE7VzlLtp-4"


async def check_catalog(path, browser, selected):
    from playwright.async_api import async_playwright

    async with async_playwright() as engine:
        app = await engine.chromium.launch(
            executable_path=browser, headless=True, chromium_sandbox=True
        )
        try:
            context = await app.new_context(offline=True)
            page = await context.new_page()
            errors = []
            remote = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "request",
                lambda req: (
                    remote.append(req.url)
                    if req.url.startswith(("https:", "http:"))
                    else None
                ),
            )
            await page.goto(path.as_uri())
            card = page.locator('[data-operation="video_download"]')
            titles = set()
            for code in ("en", "zh-Hans", "es", "fr", "ja", "ko"):
                if not await page.locator("#language").is_visible():
                    await page.locator("#settings summary").click()
                await page.select_option("#language", code)
                for site in selected:
                    await page.fill("#task-search", site["name"])
                    assert await card.is_visible()
                    if await card.get_attribute("open") is None:
                        await card.locator("summary").click()
                    detail = await card.locator("summary").get_attribute(
                        "aria-controls"
                    )
                    entry = page.locator(
                        f'#{detail} li[data-video-site="{site["id"]}"]'
                    )
                    assert (
                        await entry.is_visible()
                        and await entry.locator('[lang="en"]').count() == 0
                    )
                titles.add(await card.locator(".task-label strong").inner_text())
                assert await page.locator("html").get_attribute("lang") == code
            assert len(titles) == 6 and not remote and not errors, (
                titles,
                errors,
                remote,
            )
            print(
                json.dumps(
                    {
                        "catalog_languages": 6,
                        "catalog_sites": [s["id"] for s in selected],
                        "remote_requests": 0,
                    }
                ),
                flush=True,
            )
        finally:
            await app.close()


async def check(options, workspace):
    settings = Settings.load(ROOT, options.config)
    video_id = FEATURE if options.long_film else TRAILER
    url = options.url or f"https://youtu.be/{video_id}"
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
        + "[download]\n"
        + f"sites = {json.dumps(sorted(settings.download_sites))}\n"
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
        assert {site["id"] for site in row["sites"]} == settings.download_sites
        for site in row["sites"]:
            assert f'data-video-site="{site["id"]}"' in page
        if options.catalog_browser:
            await check_catalog(Path(page_path), options.catalog_browser, row["sites"])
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
        existing = set((workspace / "exports").rglob("*"))
        reply = await client.call_tool(
            "video_download",
            {"url": url},
            read_timeout_seconds=timedelta(
                seconds=settings.limits.timeout_seconds + 25
            ),
        )
        if options.expect_error:
            assert (
                reply.isError
                and reply.structuredContent["error"]["code"] == options.expect_error
            ), reply
            staging = workspace / "exports" / STAGING
            # The POSIX file lock keeps its inode between jobs. A failed job
            # may create the registry, but must leave no job or media file.
            created = set((workspace / "exports").rglob("*")) - existing
            assert created <= {staging, staging / "registry.lock"}, created
            print(
                json.dumps({"error": options.expect_error, "published": False}),
                flush=True,
            )
            return
        assert not reply.isError, reply.structuredContent
        post = video_post(url)
        result = reply.structuredContent
        assert (
            result["source"] == {"url": post.url}
            and result["output"]["mime_type"] == "video/mp4"
        )
        video = workspace / result["output"]["path"]
        assert (
            video.name == f"{post.site}-{post.id}.mp4"
            and video.resolve().is_relative_to(workspace / "exports")
        )
        assert video.stat().st_size == result["output"]["bytes"] > 0
        with video.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        frame = await client.call_tool(
            "video_frame",
            {
                "path": result["output"]["path"],
                "time_ms": min(1000, int(result["properties"]["duration_ms"]) // 2),
            },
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
                    "site": post.site,
                    "video_id": post.id,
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
        "--catalog-browser",
        help="Also exercise all six languages in this Chromium executable.",
    )
    target = cli.add_mutually_exclusive_group()
    target.add_argument(
        "--url", help="A public video that the publisher permits saving."
    )
    target.add_argument(
        "--long-film",
        action="store_true",
        help="Use the full Big Buck Bunny film in place of Blender's shorter Sintel trailer.",
    )
    cli.add_argument(
        "--expect-error", help="Verify the named typed error and cleanup for this URL."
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
