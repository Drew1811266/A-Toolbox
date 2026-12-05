import hashlib
from dataclasses import replace
from io import BytesIO

import pytest

from a_toolbox import models
from a_toolbox.config import Settings
from a_toolbox.registry import Registry


def test_install_validates_and_atomically_replaces(tmp_path, monkeypatch):
    data = b"verified test weights"
    item = models.Weights("test.bin", len(data), hashlib.sha256(data).hexdigest())
    monkeypatch.setitem(models.PACKS, "test", item)
    directory = tmp_path / "cache"
    directory.mkdir()
    target = directory / item.filename
    target.write_bytes(b"current")
    source = tmp_path / "weights"
    for bad in (b"bad", b"x" * len(data), data + b"x"):
        source.write_bytes(bad)
        with pytest.raises(ValueError):
            models.install("test", directory, source)
        assert (
            list(directory.iterdir()) == [target] and target.read_bytes() == b"current"
        )
    requests = []

    def download(url, timeout):
        requests.append(url)
        return BytesIO(data)

    monkeypatch.setattr("urllib.request.urlopen", download)
    assert models.install("test", directory) == target
    assert models.install("test", directory) == target
    assert requests == [item.url] and target.read_bytes() == data
    source.write_bytes(data)
    assert models.install("test", tmp_path / "offline", source).read_bytes() == data
    assert len(requests) == 1


def test_no_model_only_affects_subtitles(settings, registry, tmp_path, monkeypatch):
    def no_download(*args, **kwargs):
        pytest.fail("Discovery tried to access the network")

    monkeypatch.setattr("urllib.request.urlopen", no_download)
    registry_without_weights = Registry(replace(settings, model_directory=tmp_path))
    assert set(registry_without_weights.ready) == set(registry.ready) - {
        "media_generate_subtitles"
    }
    row = next(
        r
        for r in registry_without_weights.rows
        if r.task.name == "media_generate_subtitles"
    )
    if "media" in settings.enabled:
        assert row.state != "Ready"
    if "media_generate_subtitles" in registry.ready:
        assert "models install" in row.hint


def test_model_configuration_is_relative_to_operator_file(tmp_path):
    config = tmp_path / "operator.toml"
    config.write_text('[models]\ndirectory = "cache"\nspeech = "whisper-tiny-q5_1"\n')
    settings = Settings.load(tmp_path, config)
    assert (
        settings.model_directory == tmp_path / "cache"
        and settings.speech_model == "whisper-tiny-q5_1"
    )
    config.write_text('[models]\nspeech = "unknown"\n')
    with pytest.raises(ValueError, match="supported speech model"):
        Settings.load(tmp_path, config)
