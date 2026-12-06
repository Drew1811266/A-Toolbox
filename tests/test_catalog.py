from dataclasses import replace
from html.parser import HTMLParser

from a_toolbox.catalog import render
from a_toolbox.registry import Registry


class Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "tr" and "data-operation" in values:
            self.items[values["data-operation"]] = values["data-state"]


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
