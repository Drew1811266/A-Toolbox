"""Keep an independently owned Writer session open throughout an export."""

import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psutil
from conftest import invoke, require


def test_existing_writer_session_stays_open(service):
    require(service, "document_to_pdf")
    exe = service.registry.engines["soffice"]
    with TemporaryDirectory(prefix="at-qa-") as temp:
        profile = Path(temp)
        cmd = [
            exe,
            "-env:UserInstallation=" + profile.as_uri(),
            "--headless",
            "--norestore",
            "--nofirststartwizard",
            "--nodefault",
            f"--accept=pipe,name=at{uuid4().hex};urp;StarOffice.ServiceManager",
        ]
        with subprocess.Popen(
            cmd,
            cwd=Path(exe).parent,
            env={**os.environ, "SAL_DISABLESKIA": "1", "SAL_USE_VCLPLUGIN": "svp"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as office:
            parent = psutil.Process(office.pid)
            try:
                deadline = time.monotonic() + 45
                while (
                    not (profile / ".lock").is_file()
                    and time.monotonic() < deadline
                    and office.poll() is None
                ):
                    time.sleep(0.1)
                assert (profile / ".lock").is_file() and office.poll() is None
                assert (
                    invoke(service, "document_to_pdf", path="brief.odt")["properties"][
                        "page_count"
                    ]
                    == 2
                )
                assert office.poll() is None and (profile / ".lock").is_file()
            finally:
                children = (
                    parent.children(recursive=True) if parent.is_running() else []
                )
                for proc in [*reversed(children), parent]:
                    try:
                        proc.kill()
                    except psutil.NoSuchProcess:
                        pass
                psutil.wait_procs(children, timeout=5)
