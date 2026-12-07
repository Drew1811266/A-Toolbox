"""Finish a POSIX HTML worker and the browser Playwright launches in its own group."""

import asyncio
from contextlib import suppress
from time import monotonic

import psutil

from .contracts import ToolError


def running(process):
    try:
        return process.is_running() and process.status() not in (
            psutil.STATUS_ZOMBIE,
            psutil.STATUS_DEAD,
        )
    except psutil.NoSuchProcess:
        return False


async def wait_for_exit(processes, timeout):
    deadline = monotonic() + timeout
    active = [process for process in processes if running(process)]
    while active and monotonic() < deadline:
        await asyncio.sleep(0.02)
        active = [process for process in active if running(process)]
    return active


class PosixBrowserProcesses:
    def __init__(self, worker_pid):
        self.worker = psutil.Process(worker_pid)
        self.owned = {self.worker}
        self.next_scan = 0.0

    def _remember_children(self, parent):
        with suppress(psutil.NoSuchProcess):
            self.owned.update(parent.children(recursive=True))

    def observe(self):
        # Keep identities across a worker exit that reparents the browser.
        # psutil.Process includes creation time and checks it before signalling.
        if monotonic() >= self.next_scan:
            self._remember_children(self.worker)
            self.next_scan = monotonic() + 0.5

    async def stop(self):
        self._remember_children(self.worker)
        # Closing the worker closes its connection to the Playwright driver.
        # Give the driver and Chromium time to release their profiles normally.
        with suppress(psutil.NoSuchProcess):
            self.worker.terminate()
        active = await wait_for_exit(self.owned, 0.5)
        if not active:
            return

        # A driver can be stuck during launch or close. Stop its surviving
        # descendants from spawning more children while collecting the tree.
        visited = set()
        while active:
            process = active.pop()
            if process in visited:
                continue
            visited.add(process)
            with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                process.suspend()
                active.extend(process.children())
            with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                process.kill()
        if await wait_for_exit(visited, 2):
            raise ToolError(
                "worker_failed",
                "The browser process tree could not finish shutting down.",
            )
