from dataclasses import replace
from html.parser import HTMLParser
from types import SimpleNamespace

from a_toolbox.catalog import render
from a_toolbox.registry import Provider, Registry, Row, Task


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
        assert set(rows.items) == {
            "image_resize",
            "image_remove_background",
            "audio_trim",
            "video_frame",
            "video_detect_cuts",
            "media_generate_subtitles",
            "text_to_speech",
            "document_to_pdf",
        }
        assert {name for name, state in rows.items.items() if state == "Ready"} == set(
            registry.ready
        )
        assert "Availability checked" in html
        assert "<h1>Task library</h1>" in html
        assert set(rows.kinds["media_generate_subtitles"]) == {"audio", "video"}
        assert rows.kinds["text_to_speech"] == ["text"]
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
