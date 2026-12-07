import asyncio
import os
from contextlib import suppress

import psutil
import pytest

from a_toolbox.contracts import ToolError
from a_toolbox.worker import supervise


@pytest.mark.skipif(
    os.name != "posix", reason="Playwright starts a separate POSIX process group."
)
@pytest.mark.parametrize(
    "handler", ["a_toolbox.html_probe:capture", "a_toolbox.providers.html_render:run"]
)
@pytest.mark.parametrize("interruption", ["cancel", "timeout"])
def test_interrupted_html_worker_stops_its_detached_browser_tree(
    tmp_path, handler, interruption
):
    pytest.importorskip("playwright.sync_api")
    # Let the real Playwright launcher create its browser process group. This
    # stand-in waits for a child normally, so pipe closure cannot hide a leak.
    program = tmp_path / "test-browser"
    program.write_text(
        "#!/usr/bin/env python3\n"
        "import os, subprocess, sys\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])\n"
        "marker = Path(__file__).with_name('browser-pids')\n"
        "marker.with_suffix('.tmp').write_text(f'{os.getpid()} {child.pid}')\n"
        "marker.with_suffix('.tmp').replace(marker)\n"
        "child.wait()\n",
        encoding="utf-8",
    )
    program.chmod(0o755)
    source = tmp_path / "index.html"
    source.write_text("<!doctype html><title>One frame</title>", encoding="utf-8")
    output = tmp_path / "output"
    output.mkdir()
    payload = {
        "handler": handler,
        "operation": "html_render_video",
        "source": str(source) if handler.endswith(":run") else None,
        "output": str(output / "result.mp4"),
        "arguments": {"duration_ms": 1},
        "context": {
            "engines": {"chromium": str(program)},
            "versions": {},
            "max_pixels": 1_000_000,
            "max_output_bytes": 1_000_000,
        },
    }

    async def check():
        timeout = 4 if interruption == "timeout" else 12
        task = asyncio.create_task(supervise(payload, tmp_path, timeout, 1_000_000))
        marker = tmp_path / "browser-pids"
        processes = []
        try:
            async with asyncio.timeout(8):
                while not marker.exists():
                    if task.done():
                        await task
                    await asyncio.sleep(0.02)
            processes = [psutil.Process(int(pid)) for pid in marker.read_text().split()]
            if interruption == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(ToolError) as error:
                    await task
                assert error.value.code == "timeout"
            alive = [
                p.pid
                for p in processes
                if p.is_running() and p.status() != psutil.STATUS_ZOMBIE
            ]
            assert not alive, f"Browser processes still running after shutdown: {alive}"
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            for process in processes:
                with suppress(psutil.NoSuchProcess):
                    process.kill()

    asyncio.run(check())
