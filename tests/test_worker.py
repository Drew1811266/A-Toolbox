import asyncio
import errno
import time
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import psutil
import pytest

from a_toolbox.config import Limits
from a_toolbox.contracts import ToolError
from a_toolbox.registry import Provider, Row, Task
from a_toolbox.runtime import Runtime
from a_toolbox.workspace import Job


def test_publish_failure_preserves_source_and_allows_retry(worker, monkeypatch):
    def full_disk(*args):
        raise OSError(errno.ENOSPC, "synthetic full destination")

    args = {"path": "original.txt", "mode": "success"}
    with monkeypatch.context() as patch:
        patch.setattr(Job, "publish", full_disk)
        with pytest.raises(ToolError) as error:
            asyncio.run(worker.call("test_job", args))
        assert error.value.code == "insufficient_space"
    root = worker.workspace.root
    assert not list((root / "exports").glob("[0-9a-f]*"))
    assert (root / "original.txt").read_text() == "original"
    retry = asyncio.run(worker.call("test_job", args))
    assert (root / retry["output"]["path"]).read_bytes() == b"complete"


def test_cancel_during_snapshot_keeps_server_responsive(worker, monkeypatch):
    source = worker.workspace.root / "original.txt"
    source.write_bytes(bytes(5 * 1024 * 1024))
    original_open = Path.open
    reading = Event()
    reads = []

    def slow_open(path, mode="r", *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        if path == source and mode == "rb":
            read = stream.read

            def slow_read(size):
                reading.set()
                time.sleep(0.12)
                reads.append(size)
                return read(size)

            stream.read = slow_read
        return stream

    monkeypatch.setattr(Path, "open", slow_open)

    async def check():
        job = asyncio.create_task(
            worker.call("test_job", {"path": source.name, "mode": "success"})
        )
        while not reading.is_set():
            await asyncio.sleep(0.005)
        try:
            with pytest.raises(ToolError) as error:
                await worker.call("test_job", {"path": source.name, "mode": "success"})
            assert error.value.code == "busy"
        finally:
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
        assert len(reads) < 5
        stage = worker.workspace.root / "exports" / ".a-toolbox-staging"
        assert not list(stage.glob("[0-9a-f]*"))

    asyncio.run(check())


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
