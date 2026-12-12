import base64
import json
from dataclasses import replace
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from string import Formatter
from types import SimpleNamespace

from a_toolbox.catalog import LANGUAGES, render
from a_toolbox.messages import Message
from a_toolbox.registry import (
    CHROMIUM_HINT,
    DENO_HINT,
    DOWNLOAD_EXTRA_HINT,
    HTML_EXTRA_HINT,
    Provider,
    Registry,
    Row,
    Task,
    builtins,
)


class Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = {}
        self.kinds = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "data-operation" in values:
            self.items[values["data-operation"]] = values["data-state"]
            self.kinds[values["data-operation"]] = values.get("data-kinds", "").split()


def test_catalog_matches_registry(settings):
    for enabled in [frozenset(), frozenset({"image"}), settings.enabled]:
        registry = Registry(replace(settings, enabled=enabled))
        html = render(registry)
        rows = Rows()
        rows.feed(html)
        assert rows.items == {row.task.name: row.state for row in registry.rows}
        assert {
            task.name for provider in builtins() for task in provider.tasks
        } <= rows.items.keys()
        assert {
            "image_convert",
            "image_resize",
            "image_remove_background",
            "audio_convert",
            "audio_trim",
            "video_convert",
            "video_download",
            "video_frame",
            "video_detect_cuts",
            "media_generate_subtitles",
            "html_render_video",
            "text_to_speech",
            "document_convert",
            "document_to_pdf",
        } <= set(rows.items)
        assert {name for name, state in rows.items.items() if state == "Ready"} == set(
            registry.ready
        )
        assert "Availability checked" in html
        assert "Task library</h1>" in html
        assert set(rows.kinds["media_generate_subtitles"]) == {"audio", "video"}
        assert rows.kinds["text_to_speech"] == ["text"]
        assert rows.kinds["html_render_video"] == ["text"]
        assert rows.kinds["video_download"] == ["url"]
        assert "max_edge_px" in html and "michael" in html
        assert "example installation" not in html
        if not enabled:
            assert set(rows.items.values()) == {"Disabled"}


def test_missing_engine(settings, tmp_path):
    registry = Registry(
        replace(
            settings,
            enabled=frozenset({"media"}),
            engine_paths={
                "ffmpeg": str(tmp_path / "absent"),
                "ffprobe": str(tmp_path / "also-absent"),
            },
        )
    )
    rows = Rows()
    rows.feed(render(registry))
    assert rows.items["audio_trim"] == "Needs setup"
    assert "ffmpeg" in render(registry).lower()


def test_extension_formats_parameters_and_diagnostics_are_plain_text():
    task = Task(
        "note_export",
        "Read <draft> notes",
        "Render notes & diagrams.",
        "Text or project notes",
        "HTML document",
        {"txt": ["html", "text/html"], "myproject": ["html", "text/html"]},
        {
            "mode": {"enum": ["<draft>", "final"], "default": "<draft>"},
            "options": {"type": "object", "properties": {"theme": {"type": "string"}}},
        },
    )
    provider = Provider("my_notes", "my_notes:run", [task])
    row = Row(provider, task, "Needs setup", "Install <reader> & retry.")
    registry = SimpleNamespace(
        rows=[row], issues=[{"provider": "extra", "reason": "Check <settings>."}]
    )
    page = render(registry)
    rows = Rows()
    rows.feed(page)
    assert set(rows.kinds["note_export"]) == {"text", "other"}
    for value in (
        "note_export",
        "my_notes",
        "mode",
        "options",
        "theme",
        "&lt;draft&gt;",
        "&lt;reader&gt; &amp; retry.",
        "Check &lt;settings&gt;.",
    ):
        assert value in page
    assert "<draft>" not in page


def test_empty_registry_explains_the_empty_library():
    page = render(SimpleNamespace(rows=[], issues=[]))
    assert "No tasks are registered" in page


def test_catalog_includes_verified_examples_only_for_their_own_tasks():
    root = Path(__file__).resolve().parents[1]
    examples = root / "tasks/task-library-redesign/examples"
    rows = [
        Row(provider, task, "Ready", "")
        for provider in builtins()
        for task in provider.tasks
        if task.name in {"image_remove_background", "document_extract"}
    ]
    html = render(SimpleNamespace(rows=rows, issues=[]))
    for mime, path in [
        ("jpeg", root / "tests/fixtures/matting/mug.jpg"),
        ("png", examples / "mug-cutout.png"),
    ]:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        assert html.count(f"data:image/{mime};base64,{data}") == 1
    cited = json.loads((examples / "catalog-pages.json").read_bytes())["pages"][1]
    for line in cited["lines"]:
        assert f"Page 2 · Line {line['line']}" in html
        assert line["text"] in html
    other = [
        replace(row, provider=replace(row.provider, id="third_party")) for row in rows
    ]
    custom = render(SimpleNamespace(rows=other, issues=[]))
    assert 'class="example"' not in custom and "data:image/" not in custom
    assert 'class="parameters"' in custom


class SourceMessages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.messages = set()
        self.capture = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "data-i18n" in attrs:
            if "data-key" in attrs:
                self.messages.add(attrs["data-key"])
            else:
                self.capture = tag
        if "data-i18n-aria" in attrs:
            self.messages.add(attrs["aria-label"])
        if "data-i18n-placeholder" in attrs:
            self.messages.add(attrs["placeholder"])
        if "data-i18n-alt" in attrs:
            self.messages.add(attrs["alt"])

    def handle_data(self, data):
        if self.capture and data.strip():
            self.messages.add(data.strip())

    def handle_endtag(self, tag):
        if self.capture == tag:
            self.capture = None


def test_language_packs_cover_builtin_copy_and_preserve_placeholders():
    def fields(text):
        return {field for _, field, _, _ in Formatter().parse(text) if field}

    rows = [
        Row(
            provider,
            task,
            "Disabled",
            Message(
                "Enable the {provider} provider in project configuration.",
                provider=provider.id,
            ),
        )
        for provider in builtins()
        for task in provider.tasks
    ]
    parser = SourceMessages()
    parser.feed(render(SimpleNamespace(rows=rows, issues=[])))
    parser.feed(render(SimpleNamespace(rows=[], issues=[]), preview=True))
    parser.messages.update(
        (
            "{count} task",
            "{count} tasks",
            "{ready} of {total} ready",
            DOWNLOAD_EXTRA_HINT,
            DENO_HINT,
            HTML_EXTRA_HINT,
            CHROMIUM_HINT,
        )
    )
    locale_dir = files("a_toolbox").joinpath("assets", "locales")
    packs = [
        json.loads(locale_dir.joinpath(code + ".json").read_text(encoding="utf-8"))
        for code in LANGUAGES
        if code != "en"
    ]
    for pack in packs:
        assert parser.messages <= pack.keys()
        assert pack.keys() == packs[0].keys()
        for source, translation in pack.items():
            assert isinstance(translation, str) and translation.strip()
            assert fields(source) == fields(translation), source
