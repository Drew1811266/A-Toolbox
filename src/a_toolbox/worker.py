"""The worker waits for a private job description before loading provider code."""

import asyncio
import importlib
import json
import os
import signal
import stat
import subprocess
import sys
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path

from .contracts import Product, ToolError, WorkerContext


def load_handler(name):
    module, func = name.split(":")
    handler = getattr(importlib.import_module(module), func)
    if not callable(handler):
        raise TypeError("The registered handler must be callable.")
    return handler


def perform(payload):
    handler = load_handler(payload["handler"])
    result = handler(
        payload["operation"],
        Path(payload["source"]) if payload["source"] is not None else None,
        Path(payload["output"]),
        payload["arguments"],
        WorkerContext(**payload["context"]),
    )
    if not isinstance(result, Product):
        raise ToolError(
            "invalid_output", "The provider returned an invalid result descriptor."
        )
    return asdict(result)


def main():
    try:
        report = {"product": perform(json.load(sys.stdin.buffer))}
    except ToolError as exc:
        report = {"error": exc.as_dict()}
    except (ImportError, FileNotFoundError) as exc:
        report = {
            "error": ToolError(
                "dependency_unavailable",
                f"Worker dependency unavailable: {exc}",
                "Check the provider installation.",
            ).as_dict()
        }
    except Exception as exc:  # noqa: BLE001 - a plug-in failure must remain a structured worker result
        print(f"Provider failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        report = {
            "error": ToolError(
                "conversion_failed", "The provider could not finish the export."
            ).as_dict()
        }
    sys.stdout.buffer.write(json.dumps(report, allow_nan=False).encode("utf-8"))


def windows_job(pid):
    import win32api
    import win32con
    import win32job

    job = win32job.CreateJobObject(None, "")
    try:
        info = win32job.QueryInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation
        )
        info["BasicLimitInformation"]["LimitFlags"] |= (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        win32job.SetInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation, info
        )
        proc = win32api.OpenProcess(
            win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid
        )
        try:
            win32job.AssignProcessToJobObject(job, proc)
        finally:
            proc.Close()
        return job
    except BaseException:
        job.Close()
        raise


def check_staged_size(output_dir, max_bytes, *, recursive):
    pending = [output_dir]
    written = 0
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue  # Temporary files can disappear during the scan.
                    if stat.S_ISREG(info.st_mode):
                        written += info.st_size
                        if written > max_bytes:
                            raise ToolError(
                                "size_limit",
                                "The export exceeds the output size limit.",
                            )
                    elif (
                        recursive
                        and stat.S_ISDIR(info.st_mode)
                        and not getattr(info, "st_file_attributes", 0)
                        & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ):
                        pending.append(entry.path)
        except FileNotFoundError:
            continue


async def supervise(payload, folder, timeout, max_output):
    """Contain the worker tree before releasing its stdin; close the tree on every exit."""
    import anyio

    result_file = folder / "worker-result.json"
    log_file = folder / "worker.log"
    output = Path(payload["output"])
    options = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with result_file.open("wb") as report, log_file.open("wb") as log:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "a_toolbox.worker",
            cwd=folder,
            stdin=asyncio.subprocess.PIPE,
            stdout=report,
            stderr=log,
            **options,
        )
        job = None
        try:
            if os.name == "nt":
                job = windows_job(process.pid)
            process.stdin.write(json.dumps(payload).encode("utf-8"))
            await process.stdin.drain()
            process.stdin.close()
            async with asyncio.timeout(timeout):
                while True:
                    # Download jobs also own the JavaScript runtime's nested scratch files.
                    check_staged_size(
                        output.parent, max_output, recursive=payload["source"] is None
                    )
                    if (
                        result_file.stat().st_size > 262144
                        or log_file.stat().st_size > 2097152
                    ):
                        raise ToolError(
                            "size_limit",
                            "The provider exceeded its diagnostic output limit.",
                        )
                    try:
                        await asyncio.wait_for(process.wait(), 0.075)
                        break
                    except TimeoutError:
                        continue
        except TimeoutError as exc:
            raise ToolError(
                "timeout",
                "The conversion exceeded its time limit.",
                "Try a shorter or smaller input.",
            ) from exc
        finally:
            if os.name == "nt":
                if job is not None:
                    job.Close()
                elif process.returncode is None:
                    process.kill()
            else:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
            with anyio.CancelScope(shield=True):
                await process.wait()
    if process.returncode or result_file.stat().st_size > 262144:
        raise ToolError("worker_failed", "The conversion worker stopped unexpectedly.")
    try:
        result = json.loads(result_file.read_bytes())
        if "error" in result:
            raise ToolError(**result["error"])
        product = Product(**result["product"])
        if not isinstance(product.properties, dict) or not all(
            isinstance(s, str) and s for s in (product.engine, product.version)
        ):
            raise ValueError("Invalid result type.")
        return product
    except (ValueError, TypeError, KeyError) as exc:
        raise ToolError(
            "invalid_output", "The provider returned an invalid result."
        ) from exc


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("--check-handler", "--probe-handler"):
        try:
            handler = load_handler(sys.argv[2])
            if sys.argv[1] == "--probe-handler":
                handler()
        except ImportError:
            raise SystemExit(2) from None
        raise SystemExit(0)
    main()
