"""Exercise the generated file in an installed Chromium-based browser."""

import os
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from a_toolbox.catalog import render
from a_toolbox.registry import Provider, Row, Task, builtins


def browser_path():
    for name in (
        "chromium",
        "chromium-browser",
        "google-chrome",
        "google-chrome-stable",
    ):
        if binary := shutil.which(name):
            return binary
    for folder in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if base := os.getenv(folder):
            for suffix in (
                "Google/Chrome/Application/chrome.exe",
                "Microsoft/Edge/Application/msedge.exe",
            ):
                if (binary := Path(base) / suffix).is_file():
                    return str(binary)
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return str(mac) if mac.is_file() else None


class BrowserResult(HTMLParser):
    result = None

    def handle_starttag(self, tag, attrs):
        if tag == "html":
            self.result = dict(attrs).get("data-check")


def test_local_browser_filters_and_disclosures(tmp_path):
    binary = browser_path()
    if not binary:
        pytest.skip("Install Chrome, Chromium or Edge to exercise the local HTML page.")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("Run the browser as a non-root user with its sandbox enabled.")

    rows = []
    for provider in builtins():
        for task in provider.tasks:
            if task.name == "media_generate_subtitles":
                rows.append(
                    Row(provider, task, "Needs setup", "Install the speech model.")
                )
            else:
                rows.append(Row(provider, task, "Ready", ""))
    task = Task(
        "notes.png",
        "Export project notes",
        "Save project notes.",
        "Project file",
        "JSON",
        {"myproject": ["json", "application/json"]},
    )
    rows.append(
        Row(
            Provider("project", "project:run", [task]),
            task,
            "Disabled",
            "Enable this plug-in.",
        )
    )
    page = render(SimpleNamespace(rows=rows, issues=[]))
    checks = (
        Path(__file__).with_name("catalog_interactions.js").read_text(encoding="utf-8")
    )
    path = tmp_path / "task library.html"
    path.write_text(
        page.replace("</body>", f"<script>{checks}</script></body>"), encoding="utf-8"
    )
    proc = subprocess.run(
        [
            binary,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--disable-background-networking",
            f"--user-data-dir={tmp_path / 'profile'}",
            "--dump-dom",
            path.as_uri(),
        ],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    assert proc.returncode == 0, proc.stderr
    result = BrowserResult()
    result.feed(proc.stdout)
    assert result.result == "passed", result.result
