"""Exercise the generated file in an installed Chromium-based browser."""

import os
import shutil
import subprocess
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from a_toolbox.catalog import render
from a_toolbox.messages import Message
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


@pytest.fixture
def check_browser(tmp_path):
    binary = browser_path()
    if not binary:
        pytest.skip("Install Chrome, Chromium or Edge to exercise the local HTML page.")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("Run the browser as a non-root user with its sandbox enabled.")

    def check(page, checks, before=""):
        path = tmp_path / "task library.html"
        page = page.replace("</head>", f"<script>{before}</script></head>")
        path.write_text(
            page.replace("</body>", f"<script>{checks}</script></body>"),
            encoding="utf-8",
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

    return check


def test_local_browser_filters_and_disclosures(check_browser):

    rows = []
    for provider in builtins():
        for task in provider.tasks:
            if task.name == "media_generate_subtitles":
                rows.append(
                    Row(
                        provider,
                        task,
                        "Needs setup",
                        "Install whisper.cpp with whisper-cli or set engines.whisper-cli.",
                    )
                )
            else:
                rows.append(Row(provider, task, "Ready", ""))
    task = Task(
        "notes.png",
        "Export project notes",
        "Save project notes. ガイド",
        "Project file",
        "JSON",
        {"myproject": ["json", "application/json"]},
    )
    rows.append(
        Row(
            Provider("project", "project:run", [task]),
            task,
            "Disabled",
            Message(
                "Enable the {provider} provider in project configuration.",
                provider="project",
            ),
        )
    )
    page = render(SimpleNamespace(rows=rows, issues=[]))
    checks = (
        Path(__file__).with_name("catalog_interactions.js").read_text(encoding="utf-8")
    )
    check_browser(page, checks)


def test_offline_language_preference_on_reopen_and_when_storage_is_blocked(
    check_browser,
):
    page = render(SimpleNamespace(rows=[], issues=[]))

    def switch(initial, target):
        return f"""
        const option = document.querySelector("#settings select");
        if (document.documentElement.lang === "{initial}" && option) {{
          document.querySelector("#settings summary").click();
          option.focus();
          option.value = "{target}";
          option.dispatchEvent(new Event("change"));
          if (document.documentElement.lang === "{target}") document.documentElement.dataset.check = "passed";
        }}"""

    check_browser(
        page,
        switch("en", "ja"),
        "Object.defineProperty(navigator, 'language', {value: 'fr'});",
    )
    check_browser(page, switch("ja", "ko"))
    check_browser(
        page,
        switch("en", "zh-Hans")
        + """
        const notice = document.getElementById("session-language");
        if (notice.hidden || !notice.innerText.includes("本次访问")) document.documentElement.dataset.check = "Session notice: " + notice.hidden + " / " + notice.innerText;
        """,
        "Object.defineProperty(window, 'localStorage', {get() { throw new DOMException('Blocked', 'SecurityError'); }});",
    )
    check_browser(page, switch("ko", "en"))
    check_browser(
        page,
        switch("en", "fr"),
        "Storage.prototype.getItem = () => 'unsupported-locale';",
    )


def test_japanese_and_korean_filters_fit_on_a_narrow_screen(check_browser):
    rows = [Row(p, t, "Ready", "") for p in builtins() for t in p.tasks]
    page = render(SimpleNamespace(rows=rows, issues=[]))
    checks = """
    try {
      const language = document.getElementById("language");
      const canvas = document.createElement("canvas").getContext("2d");
      for (const code of ["ja", "ko"]) {
        language.value = code;
        language.dispatchEvent(new Event("change"));
        if (innerWidth !== 320 || document.documentElement.scrollWidth > innerWidth)
          throw new Error(code + " library exceeds the mobile viewport");
        for (const id of ["file-type", "availability"]) {
          const control = document.getElementById(id);
          const style = getComputedStyle(control);
          canvas.font = style.font;
          const space = control.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
          if (canvas.measureText(control.selectedOptions[0].text).width > space + 2)
            throw new Error(code + " filter label clipped: " + id);
        }
      }
      parent.document.documentElement.dataset.check = "passed";
    } catch (error) { parent.document.documentElement.dataset.check = error.message; }
    """
    page = page.replace("</body>", f"<script>{checks}</script></body>")
    # A frame gives headless desktop browsers a real 320 CSS pixel viewport.
    frame = f'<iframe width="320" height="820" srcdoc="{escape(page)}"></iframe>'
    check_browser(f"<html><head></head><body>{frame}</body></html>", "")
