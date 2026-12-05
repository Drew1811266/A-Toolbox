import hashlib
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

    def download(request, timeout):
        requests.append(request.full_url.split("?")[0])
        return response(data)

    monkeypatch.setattr("urllib.request.urlopen", download)
    assert models.install("test", directory) == target
    assert models.install("test", directory) == target
    assert requests == [item.url] and target.read_bytes() == data
    source.write_bytes(data)
    assert models.install("test", tmp_path / "offline", source).read_bytes() == data
    assert len(requests) == 1


def response(data, status=200, byte_range=None):
    stream = BytesIO(data)
    stream.status = status
    stream.headers = {"Content-Range": byte_range} if byte_range else {}
    return stream


@pytest.mark.parametrize("full_fallback", [False, True])
def test_interrupted_download_resumes_verified_bytes(
    tmp_path, monkeypatch, full_fallback
):
    data = b"abcdefghijkl"
    pack = models.Weights(
        "test.onnx",
        len(data),
        hashlib.sha256(data).hexdigest(),
        "org/cutout",
        "fixed",
    )
    monkeypatch.setitem(models.PACKS, "test", pack)
    monkeypatch.setattr(models, "DOWNLOAD_BLOCK", 8)
    calls = []

    def download(request, timeout):
        assert request.full_url.startswith(
            "https://huggingface.co/org/cutout/resolve/fixed/test.onnx?"
        )
        calls.append(request.get_header("Range"))
        if len(calls) == 1:
            # Network interruption after three valid bytes of the requested eight.
            return response(data[:3], 206, "bytes 0-7/12")
        if full_fallback:
            return response(data)
        if len(calls) == 2:
            return response(data[3:11], 206, "bytes 3-10/12")
        return response(data[11:], 206, "bytes 11-11/12")

    monkeypatch.setattr("urllib.request.urlopen", download)
    assert models.install("test", tmp_path).read_bytes() == data
    assert calls == (
        ["bytes=0-7", "bytes=3-10"]
        if full_fallback
        else ["bytes=0-7", "bytes=3-10", "bytes=11-11"]
    )
    assert not list(tmp_path.glob(".install-*"))


def test_wrong_range_never_replaces_previous_model(tmp_path, monkeypatch):
    data = b"abcd"
    monkeypatch.setitem(
        models.PACKS,
        "test",
        models.Weights("test.onnx", 4, hashlib.sha256(data).hexdigest()),
    )
    path = tmp_path / "test.onnx"
    path.write_bytes(b"existing")
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda *args, **kw: response(data, 206, "bytes 1-4/5")
    )
    with pytest.raises(ValueError, match="byte range"):
        models.install("test", tmp_path)
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == b"existing"


@pytest.mark.parametrize(
    "task,setting",
    [("media_generate_subtitles", "speech"), ("image_remove_background", "matting")],
)
def test_missing_weights_only_affect_their_task(
    settings, registry, monkeypatch, task, setting
):
    def no_download(*args, **kwargs):
        pytest.fail("Discovery tried to access the network")

    monkeypatch.setattr("urllib.request.urlopen", no_download)
    missing = models.PACKS[
        settings.speech_model if setting == "speech" else models.MATTING_MODEL
    ]
    original = models.verified
    monkeypatch.setattr(
        models, "verified", lambda path, pack: pack != missing and original(path, pack)
    )
    registry_without_weights = Registry(settings)
    assert set(registry_without_weights.ready) == set(registry.ready) - {task}
    row = next(r for r in registry_without_weights.rows if r.task.name == task)
    assert row.state != "Ready"
    if task in registry.ready:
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
    config.write_text(f'[models]\nspeech = "{models.MATTING_MODEL}"\n')
    with pytest.raises(ValueError, match="supported speech model"):
        Settings.load(tmp_path, config)
