import asyncio
import json
import sys
from dataclasses import replace
from types import SimpleNamespace

from conftest import ROOT

from a_toolbox.catalog import render
from a_toolbox.registry import Registry
from a_toolbox.runtime import Runtime


def test_extension_metadata_and_schema_failures(settings, tmp_path, monkeypatch):
    package = ROOT / "examples/text-stats/a_toolbox_text_stats"
    descriptor = json.loads((package / "provider.json").read_text())
    base = tmp_path / "a_toolbox_text_stats"
    base.mkdir()
    valid = base / "provider.json"
    valid.write_text(json.dumps(descriptor))
    bad = json.loads(valid.read_text())
    bad["operations"][0]["parameters"] = {"broken": {"type": "unknown"}}
    (base / "bad.json").write_text(json.dumps(bad))
    eps = [
        SimpleNamespace(
            name=name,
            value=f"a_toolbox_text_stats:{stem}",
            dist=SimpleNamespace(locate_file=lambda p: tmp_path / p),
        )
        for name, stem in [("text_stats", "provider"), ("broken", "bad")]
    ]
    monkeypatch.setattr(
        "a_toolbox.registry.metadata.entry_points", lambda **kwargs: eps
    )
    monkeypatch.setenv("PYTHONPATH", str(package.parent))
    opts = replace(settings, workspace=tmp_path, enabled=frozenset({"text_stats"}))
    registry = Registry(opts)
    assert set(registry.ready) == {"text_count"}
    assert [x["provider"] for x in registry.issues] == ["broken"]
    assert "text_count" in render(registry)
    assert "a_toolbox_text_stats" not in sys.modules
    (tmp_path / "note.txt").write_bytes(b"Hello\nworld\n")
    result = asyncio.run(
        Runtime(opts, registry).call("text_count", {"path": "note.txt"})
    )
    assert json.loads((tmp_path / result["output"]["path"]).read_bytes()) == {
        "characters": 12,
        "lines": 2,
    }
    bad["operations"] = descriptor["operations"]
    (base / "bad.json").write_text(json.dumps(bad))
    conflict = Registry(replace(opts, enabled=frozenset({"text_stats", "broken"})))
    assert not conflict.ready and "Conflicting tool name" in render(conflict)
