from dataclasses import replace

from a_toolbox.registry import Registry, builtins


def test_missing_pillow_metadata_preserves_status(settings, monkeypatch):
    from importlib.metadata import PackageNotFoundError

    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr("a_toolbox.registry.metadata.version", missing)
    registry = Registry(replace(settings, enabled=frozenset({"image"})))
    assert not registry.ready
    assert {task.name for provider in builtins() for task in provider.tasks} <= {
        t["id"] for t in registry.status()["tasks"]
    }
    assert "Pillow" in next(
        row.hint for row in registry.rows if row.task.name == "image_resize"
    )
    assert "matting extra" in next(
        row.hint for row in registry.rows if row.task.name == "image_remove_background"
    )


def test_broken_native_image_import_is_not_ready(settings, tmp_path, monkeypatch):
    package = tmp_path / "PIL"
    package.mkdir()
    (package / "__init__.py").write_text(
        'raise ImportError("unavailable test library")'
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    registry = Registry(replace(settings, enabled=frozenset({"image"})))
    assert (
        next(row.state for row in registry.rows if row.task.name == "image_resize")
        == "Needs setup"
    )


def test_unrelated_binary_cannot_break_other_providers(settings, registry, monkeypatch):
    monkeypatch.setattr("a_toolbox.registry.probe", lambda *args: "another program")
    option = replace(settings, enabled=frozenset({"media", "image"}))
    # Supply existing paths so the engine version check runs on every host.
    from sys import executable

    broken = Registry(
        replace(option, engine_paths={"ffmpeg": executable, "ffprobe": executable})
    )
    assert "image_resize" in broken.ready
    assert ("text_to_speech" in broken.ready) == ("text_to_speech" in registry.ready)
    assert {
        "video_frame",
        "audio_trim",
        "video_detect_cuts",
        "media_generate_subtitles",
        "audio_convert",
        "video_convert",
    }.isdisjoint(broken.ready)
