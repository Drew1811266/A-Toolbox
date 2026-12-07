"""Qualify the installed Chromium with a 2 x 2 offline screenshot."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .contracts import Product, ToolError
from .worker import supervise


def capture(operation, source, output, arguments, context):
    """Worker entry point. The browser opens its built-in blank page."""
    from playwright.sync_api import Error, sync_playwright

    from .providers.html_render import BROWSER_ARGS

    with ExitStack() as resources:
        try:
            driver = resources.enter_context(sync_playwright())
        except (Error, OSError, RuntimeError) as exc:
            raise ToolError(
                "dependency_unavailable", "Playwright could not start."
            ) from exc
        executable = Path(
            context.engines.get("chromium") or driver.chromium.executable_path
        ).resolve()
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise ToolError(
                "browser_unavailable", "The Chromium executable is missing."
            )
        browser = resources.enter_context(
            driver.chromium.launch(
                executable_path=executable,
                headless=True,
                chromium_sandbox=True,
                args=list(BROWSER_ARGS),
                timeout=6000,
            )
        )
        isolated = resources.enter_context(
            browser.new_context(
                offline=True,
                accept_downloads=False,
                service_workers="block",
                viewport={"width": 2, "height": 2},
            )
        )
        pixels = isolated.new_page().screenshot(type="png", timeout=4000)
        if not pixels.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ToolError("invalid_output", "Chromium could not capture a PNG.")
        return Product({"executable": str(executable)}, "Chromium", browser.version)


def qualify(executable):
    # Discovery is synchronous and can be called from an existing event loop.
    # The worker supervisor owns the browser process tree and the launch deadline.
    with (
        TemporaryDirectory(prefix="at-chromium-") as temp,
        ThreadPoolExecutor(1) as pool,
    ):
        folder = Path(temp).resolve()
        staged = folder / "out"
        staged.mkdir()
        limit = 256 * 1024
        payload = {
            "handler": "a_toolbox.html_probe:capture",
            "operation": "probe",
            "source": None,
            "output": str(staged / "sample.png"),
            "arguments": {},
            "context": {
                "engines": {"chromium": executable} if executable else {},
                "versions": {},
                "max_pixels": 4,
                "max_output_bytes": limit,
            },
        }
        return pool.submit(asyncio.run, supervise(payload, folder, 15, limit)).result()
