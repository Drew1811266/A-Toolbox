"""Exercise the generated file in an installed Chromium-based browser."""

import os
import shutil
import subprocess
from dataclasses import replace
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from a_toolbox.catalog import render
from a_toolbox.messages import Message
from a_toolbox.registry import (
    DOWNLOAD_EXTRA_HINT,
    Provider,
    Registry,
    Row,
    Task,
    builtins,
    conversion_task,
)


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
                "--window-size=1440,1024",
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
            elif task.name == "video_download":
                rows.append(Row(provider, task, "Needs setup", DOWNLOAD_EXTRA_HINT))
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


def test_html_animation_search_and_setup_in_each_language(
    check_browser, settings, tmp_path
):
    registry = Registry(
        replace(
            settings,
            enabled=frozenset({"html"}),
            engine_paths={"chromium": str(tmp_path / "missing-chromium")},
        )
    )
    check_browser(
        render(registry),
        """
      try {
        const change = (id, value) => {
          const el = document.getElementById(id);
          el.value = value;
          el.dispatchEvent(new Event(id === "task-search" ? "input" : "change"));
        };
        const task = document.querySelector('[data-operation="html_render_video"]');
        if (!task) throw Error("The HTML renderer is missing from the library");
        const detail = document.getElementById(task.querySelector("summary").getAttribute("aria-controls"));
        change("file-type", "text");
        change("availability", "Ready");
        if (!task.hidden) throw Error("Missing dependency reported as ready");
        change("availability", "Needs setup");
        for (const name of ["scenes/opening credits.HTML", ".htm"]) {
          change("task-search", name);
          const visible = document.querySelectorAll(".task:not([hidden])");
          if (visible.length !== 1 || visible[0] !== task) throw Error("Input lookup: " + name);
        }
        task.querySelector("summary").click();
        const params = Array.from(detail.querySelectorAll(".parameters dt code"), el => el.textContent);
        for (const name of ["path", "duration_ms", "fps", "width", "height", "assets"]) {
          if (!params.includes(name)) throw Error("Missing agent parameter: " + name);
        }
        const hints = new Set();
        for (const [locale, query, silent] of [
          ["en", "animation", "silent"], ["zh-Hans", "动画", "无声"],
          ["es", "animación", "sin audio"], ["fr", "animation", "sans son"],
          ["ja", "アニメーション", "無音"], ["ko", "애니메이션", "무음"],
        ]) {
          change("language", locale);
          change("task-search", query);
          if (task.hidden || !detail.querySelector(".description").innerText.includes(silent))
            throw Error(locale + " local animation search or silent output description");
          if (!detail.querySelector(".from").innerText.includes("HTML") || !detail.querySelector(".to").innerText.includes("MP4"))
            throw Error(locale + " input and output labels");
          const hint = detail.querySelector(".remedy").innerText;
          if (!hint.includes("Playwright") || detail.querySelector('[data-i18n][lang="en"]'))
            throw Error(locale + " untranslated task details or setup hint: " + hint);
          hints.add(hint);
        }
        if (hints.size !== 6) throw Error("Setup instructions fell back to English");
        document.documentElement.dataset.check = "passed";
      } catch (e) { document.documentElement.dataset.check = e.message; }
    """,
    )


def test_partial_pdf_readiness_precedes_the_example(check_browser):
    provider = next(p for p in builtins() if p.id == "library")
    pdf = next(t for t in provider.tasks if t.name == "document_extract")
    row = Row(
        provider,
        pdf,
        "Ready",
        "",
        mode_hints={"native": "", "ocr": "Install the ocr extra for scanned PDFs."},
    )
    check_browser(
        render(SimpleNamespace(rows=[row], issues=[])),
        """
        try {
          const selected = document.getElementById("task-inspector");
          const native = selected.querySelector('[data-search-mode="native"]');
          const ocr = selected.querySelector('[data-search-mode="ocr"]');
          const example = selected.querySelector(".example");
          if (!native.innerText.includes("Ready") || !ocr.innerText.includes("Needs setup") ||
              !ocr.innerText.includes("ocr extra") || ocr.getBoundingClientRect().bottom > example.getBoundingClientRect().top)
            throw Error("Native and OCR readiness must be visible before the example");
          document.documentElement.dataset.check = "passed";
        } catch (error) { document.documentElement.dataset.check = error.message; }
        """,
    )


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


def test_filename_and_availability_filter_each_conversion_direction(check_browser):
    from a_toolbox.routes import Route

    routes = (
        Route("png", "jpeg", ("png",), "jpg", "image/jpeg", "still", "", ""),
        Route(
            "png",
            "webp",
            ("png",),
            "webp",
            "image/webp",
            "still",
            "",
            "",
            ("webp.encoder",),
        ),
        Route("jpeg", "png", ("jpeg", "jpg"), "png", "image/png", "still", "", ""),
    )
    task = Task(
        "demo_convert",
        "Convert an image",
        "Export a still image.",
        "Image",
        "Image",
        routes=routes,
    )
    row = Row(Provider("demo", "demo:run", [task]), task, "Ready", "", available=set())
    page = render(SimpleNamespace(rows=[row], issues=[]))
    check_browser(
        page,
        """
      try {
        const task = document.querySelector('[data-operation="demo_convert"]');
        const detail = document.getElementById(task.querySelector("summary").getAttribute("aria-controls"));
        const change = (id, value) => {
          const el = document.getElementById(id);
          el.value = value;
          el.dispatchEvent(new Event(id === "task-search" ? "input" : "change"));
        };
        const pairs = () => [...detail.querySelectorAll("[data-route-target]:not([hidden])")]
          .map(e => e.dataset.routeSource + "/" + e.dataset.routeTarget).sort().join(",");
        change("task-search", "icons/new logo.png");
        if (task.hidden || pairs() !== "png/jpeg,png/webp") throw Error("PNG targets: " + pairs());
        if (!detail.querySelector(".status").textContent.includes("1 of 2 ready"))
          throw Error("Partial availability hidden");
        change("task-search", "webp");
        change("availability", "Ready");
        if (!task.hidden) throw Error("An unrelated ready pair matched WebP");
        change("task-search", "icons/new logo.png");
        change("availability", "Needs setup");
        if (task.hidden || pairs() !== "png/webp") throw Error("Unavailable direction missing");
        if (!task.open || !detail.innerText.includes("webp.encoder")) throw Error("Missing setup hint");
        if (!detail.querySelector(".parameters").innerText.includes("jpeg, png")) throw Error("Missing ready format choices");
        change("language", "ja");
        if (!detail.querySelector(".status").textContent.includes("要設定"))
          throw Error("Wrong localized direction status");
        change("task-search", "photos/test.JPG");
        if (!task.hidden) throw Error("An unrelated direction matched Needs setup");
        change("availability", "Ready");
        if (task.hidden || pairs() !== "jpeg/png") throw Error("JPEG alias did not match");
        document.documentElement.dataset.check = "passed";
      } catch (e) { document.documentElement.dataset.check = e.message; }
    """,
    )


def test_filename_shows_only_the_matching_audio_setup_hint_in_each_language(
    check_browser,
):
    task = conversion_task("audio_convert")
    available = {need for route in task.routes for need in route.needs} - {
        "ffmpeg.encoder.flac",
        "ffmpeg.muxer.wav",
    }
    row = Row(Provider("media", "demo:run", [task]), task, "Ready", "", available)
    page = render(SimpleNamespace(rows=[row], issues=[]))
    check_browser(
        page,
        """
      try {
        const task = document.querySelector('[data-operation="audio_convert"]');
        const detail = document.getElementById(task.querySelector("summary").getAttribute("aria-controls"));
        const change = (id, value) => {
          const el = document.getElementById(id);
          el.value = value;
          el.dispatchEvent(new Event(id === "task-search" ? "input" : "change"));
        };
        const remedy = () => detail.querySelector(".remedy").innerText.trim();
        const general = new Set(), specific = new Set();
        for (const locale of ["en", "zh-Hans", "es", "fr", "ja", "ko"]) {
          change("language", locale);
          change("task-search", "interview.FLAC");
          if (task.hidden || !remedy().includes("ffmpeg.muxer.wav") || remedy().includes("ffmpeg.encoder.flac"))
            throw Error(locale + " FLAC input: " + remedy());
          specific.add(remedy());
          change("task-search", "interview.wav");
          if (!remedy().includes("ffmpeg.encoder.flac") || remedy().includes("ffmpeg.muxer.wav"))
            throw Error(locale + " WAV input: " + remedy());
          change("task-search", "");
          if (!remedy().includes("toolbox_status")) throw Error(locale + " whole task: " + remedy());
          general.add(remedy());
        }
        if (specific.size !== 6 || general.size !== 6) throw Error("Setup instructions fell back to English");
        document.documentElement.dataset.check = "passed";
      } catch (e) { document.documentElement.dataset.check = e.message; }
    """,
    )
