"""Exercise the installed library CLI and the four workflows over a real MCP session."""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path

from asset_workflow_fixtures import catalog_pdf, drawings, scanned_page
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
OPERATIONS = (
    "asset_inspect",
    "document_extract",
    "media_generate_subtitles",
    "asset_search",
)


async def check_library(catalog, browser):
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        app = await playwright.chromium.launch(
            executable_path=str(browser), headless=True
        )
        try:
            context = await app.new_context(offline=True)
            page = await context.new_page()
            await page.goto(catalog.as_uri())
            ready_tools = await page.locator('.task[data-state="Ready"]').evaluate_all(
                """rows => rows.map(row => {
                  const id = row.querySelector("summary").getAttribute("aria-controls");
                  return document.getElementById(id).querySelector(".identity code").textContent;
                })"""
            )
            titles = {name: set() for name in OPERATIONS}
            for locale in ("en", "zh-Hans", "es", "fr", "ja", "ko"):
                if not await page.locator("#language").is_visible():
                    await page.locator("#settings summary").click()
                await page.select_option("#language", locale)
                for name in OPERATIONS:
                    await page.fill("#task-search", name)
                    card = page.locator(f'[data-operation="{name}"]')
                    assert await card.is_visible()
                    titles[name].add(
                        await card.locator(".task-label strong").inner_text()
                    )
            assert all(len(values) == 6 for values in titles.values()), titles
            return set(ready_tools)
        finally:
            await app.close()


async def check(workspace, options):
    collection = workspace / "collection"
    collection.mkdir()
    catalog_pdf(collection / "catalog.pdf")
    (collection / "interview.srt").write_text(
        "1\n00:00:05,250 --> 00:00:07,000\nSend the yellow suitcase.\n",
        encoding="utf-8",
    )
    shutil.copyfile(ROOT / "tests/fixtures/spoken/briefing.mp4", workspace / "talk.mp4")
    args = ["--workspace", str(workspace), "--config", str(options.config.resolve())]
    cli = [
        str(
            Path(sys.executable).with_name(
                "a-toolbox.exe" if os.name == "nt" else "a-toolbox"
            )
        )
    ]
    env = {**os.environ, "UV_OFFLINE": "1", "PYTHONUTF8": "1"}
    catalog = Path(
        (
            await asyncio.to_thread(
                subprocess.check_output,
                [*cli, "tasks", "--no-open", *args],
                env=env,
                cwd=workspace,
                text=True,
                timeout=90,
            )
        ).strip()
    )
    assert all(
        f'data-operation="{name}"' in catalog.read_text(encoding="utf-8")
        for name in OPERATIONS
    )
    ready_tools = (
        await check_library(catalog, options.catalog_browser)
        if options.catalog_browser
        else None
    )
    if options.project:
        cfg = tomllib.loads((ROOT / ".codex/config.toml").read_text())["mcp_servers"][
            "a_toolbox"
        ]
        params = StdioServerParameters(
            command=cfg["command"], args=[*cfg["args"], *args], env=env, cwd=ROOT
        )
    else:
        params = StdioServerParameters(
            command=cli[0], args=[*cli[1:], "serve", *args], env=env, cwd=workspace
        )
    times = {}
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(
            reader, writer, read_timeout_seconds=timedelta(seconds=960)
        ) as client,
    ):
        await client.initialize()
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        if ready_tools is not None:
            assert ready_tools == set(tools) - {"toolbox_status"}
        assert {"asset_inspect", "document_extract", "asset_search"} <= tools.keys()

        async def export(name, **kwargs):
            before = time.perf_counter()
            outcome = await client.call_tool(name, kwargs)
            times.setdefault(name, []).append(round(time.perf_counter() - before, 2))
            assert not outcome.isError, outcome.structuredContent
            result = outcome.structuredContent
            path = workspace / result["output"]["path"]
            assert path.stat().st_size == result["output"]["bytes"]
            return path

        inspected = json.loads(
            (await export("asset_inspect", path="talk.mp4")).read_bytes()
        )
        assert {s["codec_name"] for s in inspected["streams"]} == {"aac", "h264"}
        document = json.loads(
            (
                await export("document_extract", path="collection/catalog.pdf")
            ).read_bytes()
        )
        assert "Yellow suitcase 72.50" in " ".join(document["pages"][1]["text"].split())
        assert (
            document["pages"][1]["page"] == 2
            and "72.50" not in document["pages"][0]["text"]
        )
        result = json.loads(
            (
                await export("asset_search", path="collection", query="yellow suitcase")
            ).read_bytes()
        )
        assert any(
            m["path"] == "collection/catalog.pdf" and m["page"] == 2
            for m in result["matches"]
        )
        assert any(
            m["path"] == "collection/interview.srt" and m["start_ms"] == 5250
            for m in result["matches"]
        )
        if options.ocr:
            scanned_page(workspace / "scan.pdf")
            result = json.loads(
                (await export("document_extract", path="scan.pdf")).read_bytes()
            )
            (page,) = result["pages"]
            assert page["method"] == "ocr" and page["page"] == 1
            assert [line["text"] for line in page["lines"]] == [
                "Yellow suitcase 72.50",
                "Green suitcase 65.00",
            ]
        if options.visual:
            gallery = workspace / "gallery"
            gallery.mkdir()
            for index, image in enumerate(drawings()):
                image.save(gallery / f"{index}.png")
            result = json.loads(
                (
                    await export(
                        "asset_search",
                        path="gallery",
                        mode="visual",
                        query="a bright yellow suitcase with wheels",
                        limit=2,
                    )
                ).read_bytes()
            )
            assert (
                result["matches"][0]["path"] == "gallery/1.png"
                and len(result["matches"]) == 2
            )
        if options.speech:
            lang = tools["media_generate_subtitles"].inputSchema["properties"][
                "language"
            ]
            assert (
                set(lang["enum"]) == {"en", "zh", "es", "fr", "ja", "ko"}
                and lang["default"] == "en"
            )
            srt = await export(
                "media_generate_subtitles", path="talk.mp4", language="en"
            )
            assert "-->" in srt.read_text(encoding="utf-8")
            result = json.loads(
                (
                    await export("asset_search", path="exports", query="country")
                ).read_bytes()
            )
            assert any(
                m["path"] == srt.relative_to(workspace).as_posix()
                for m in result["matches"]
            )
    print(
        json.dumps(
            {
                "version": version("a-toolbox"),
                "seconds": times,
                "browser": bool(options.catalog_browser),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument(
        "--project",
        action="store_true",
        help="Launch the MCP server with this project's Codex configuration.",
    )
    parser.add_argument(
        "--speech", action="store_true", help="Exercise the installed speech pack."
    )
    parser.add_argument(
        "--ocr",
        action="store_true",
        help="Read a scanned price row with the installed OCR pack.",
    )
    parser.add_argument(
        "--visual",
        action="store_true",
        help="Rank actual images with the installed visual pack.",
    )
    parser.add_argument(
        "--catalog-browser",
        type=Path,
        help="Exercise all six locales in this Chromium.",
    )
    with tempfile.TemporaryDirectory(prefix="asset-workflows-") as temp:
        asyncio.run(check(Path(temp).resolve(), parser.parse_args()))
