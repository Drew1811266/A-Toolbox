"""Exercise cancellation at the MCP boundary while a real worker and child are alive."""

import asyncio
import json
import os
import sys
from pathlib import Path

import psutil
import pytest
from conftest import ROOT


@pytest.mark.parametrize("signal", ["cancel_request", "close_stdio"])
def test_mcp_interrupt_reaps_worker_and_child(tmp_path, signal):
    package = tmp_path / "lifecycle_provider"
    package.mkdir()
    (package / "__init__.py").touch()
    task = {
        "name": "test_wait",
        "title": "Wait",
        "description": "Wait for cancellation",
        "input_label": "TXT",
        "output_label": "TXT",
        "formats": {"txt": ["txt", "text/plain"]},
        "parameters": {"mode": {"type": "string"}},
        "required": ["mode"],
    }
    (package / "descriptor.json").write_text(
        json.dumps(
            {"api_major": 1, "handler": "support_worker:run", "operations": [task]}
        )
    )
    dist = tmp_path / "lifecycle_test-0.1.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: lifecycle-test\nVersion: 0.1\n"
    )
    (dist / "entry_points.txt").write_text(
        "[a_toolbox.providers]\nlifecycle = lifecycle_provider:descriptor\n"
    )
    config = tmp_path / "test.toml"
    config.write_text('enabled=["lifecycle"]\n')
    (tmp_path / "source.txt").write_text("original")

    async def exercise():
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(
                map(str, (tmp_path, Path(__file__).parent.resolve()))
            ),
        }
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "a_toolbox",
            "serve",
            "--workspace",
            str(tmp_path),
            "--config",
            str(config),
            cwd=ROOT,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )

        async def send(message):
            proc.stdin.write(
                (json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode()
            )
            await proc.stdin.drain()

        try:
            async with asyncio.timeout(18):
                await send(
                    {
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-11-25",
                            "capabilities": {},
                            "clientInfo": {"name": "fixture", "version": "1"},
                        },
                    }
                )
                assert json.loads(await proc.stdout.readline())["id"] == 1
                await send({"method": "notifications/initialized"})
                await send(
                    {
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "test_wait",
                            "arguments": {"path": "source.txt", "mode": "wait"},
                        },
                    }
                )
                staging = tmp_path / "exports" / ".a-toolbox-staging"
                while not (pids := list(staging.glob("*/test-child.pid"))):
                    await asyncio.sleep(0.02)
                child = psutil.Process(int(pids[0].read_text()))
                if signal == "cancel_request":
                    await send(
                        {
                            "method": "notifications/cancelled",
                            "params": {"requestId": 2, "reason": "stop the test job"},
                        }
                    )
                    while pids[0].exists():
                        await asyncio.sleep(0.02)
                proc.stdin.close()
                assert await proc.wait() == 0
                assert not pids[0].exists()
                assert not child.is_running() or child.status() == psutil.STATUS_ZOMBIE
                assert not list(staging.parent.glob("[0-9a-f]*"))
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    asyncio.run(exercise())
