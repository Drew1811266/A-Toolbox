import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from a_toolbox.config import Limits
from a_toolbox.contracts import ToolError
from a_toolbox.registry import Provider, Row, Task
from a_toolbox.runtime import Runtime


@pytest.fixture
def worker(tmp_path, settings, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.resolve()))
    task = Task(
        "test_job",
        "Test",
        "Lifecycle check",
        "TXT",
        "TXT",
        {"txt": ["txt", "text/plain"]},
        {"mode": {"type": "string"}},
        ["mode"],
    )
    row = Row(Provider("test", "support_worker:run", [task]), task, "Ready", "")
    registry = SimpleNamespace(
        ready={task.name: row}, rows=[row], engines={}, versions={}
    )
    (tmp_path / "original.txt").write_text("original")
    return Runtime(
        replace(
            settings,
            workspace=tmp_path,
            limits=Limits(timeout_seconds=3, max_output_bytes=128),
        ),
        registry,
    )


@pytest.mark.parametrize(
    "mode,code",
    [("partial", "conversion_failed"), ("wait", "timeout"), ("large", "size_limit")],
)
def test_interrupted_job_allows_retry(worker, mode, code):
    async def check():
        with pytest.raises(ToolError) as error:
            await worker.call("test_job", {"path": "original.txt", "mode": mode})
        assert error.value.code == code
        root = worker.workspace.root
        assert (root / "original.txt").read_text() == "original"
        assert not list((root / "exports").glob("[0-9a-f]*"))
        assert not list((root / "exports" / ".a-toolbox-staging").glob("[0-9a-f]*"))
        result = await worker.call(
            "test_job", {"path": "original.txt", "mode": "success"}
        )
        assert (root / result["output"]["path"]).read_bytes() == b"complete"

    asyncio.run(check())


def test_busy_and_cancel_stop_converter_tree(worker):
    async def check():
        job = asyncio.create_task(
            worker.call("test_job", {"path": "original.txt", "mode": "wait"})
        )
        stage = worker.workspace.root / "exports" / ".a-toolbox-staging"
        async with asyncio.timeout(2.5):
            while not (files := list(stage.glob("*/test-child.pid"))):
                await asyncio.sleep(0.02)
        child = psutil.Process(int(files[0].read_text()))
        try:
            with pytest.raises(ToolError) as error:
                await worker.call(
                    "test_job", {"path": "original.txt", "mode": "success"}
                )
            assert error.value.code == "busy" and error.value.retryable
        finally:
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
        assert not child.is_running() or child.status() == psutil.STATUS_ZOMBIE
        assert not list(stage.glob("*/test-child.pid"))
        assert not list(stage.parent.glob("[0-9a-f]*"))

    asyncio.run(check())
