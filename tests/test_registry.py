from dataclasses import replace

from a_toolbox.registry import Registry


def test_unrelated_binary_cannot_break_other_providers(settings, monkeypatch):
    monkeypatch.setattr("a_toolbox.registry.probe", lambda *args: "another program")
    option = replace(settings, enabled=frozenset({"media", "image"}))
    # Supply existing paths so the engine version check runs on every host.
    from sys import executable

    registry = Registry(
        replace(option, engine_paths={"ffmpeg": executable, "ffprobe": executable})
    )
    assert set(registry.ready) == {"image_resize"}
    assert all(
        row.state != "Ready" for row in registry.rows if row.provider.id == "media"
    )
