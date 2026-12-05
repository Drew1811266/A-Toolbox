from dataclasses import replace

from a_toolbox.registry import Registry


def test_missing_pillow_metadata_preserves_status(settings, monkeypatch):
    from importlib.metadata import PackageNotFoundError

    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr("a_toolbox.registry.metadata.version", missing)
    registry = Registry(replace(settings, enabled=frozenset({"image"})))
    assert not registry.ready and len(registry.status()["tasks"]) == 7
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


def test_unrelated_binary_cannot_break_other_providers(settings, monkeypatch):
    monkeypatch.setattr("a_toolbox.registry.probe", lambda *args: "another program")
    option = replace(settings, enabled=frozenset({"media", "image"}))
    # Supply existing paths so the engine version check runs on every host.
    from sys import executable

    registry = Registry(
        replace(option, engine_paths={"ffmpeg": executable, "ffprobe": executable})
    )
    assert "image_resize" in registry.ready
    assert all(row.provider.id == "image" for row in registry.ready.values())
    assert all(
        row.state != "Ready" for row in registry.rows if row.provider.id == "media"
    )
