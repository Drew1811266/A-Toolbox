import uuid
from dataclasses import replace

import pytest
from conftest import invoke
from PIL import Image

from a_toolbox.contracts import ToolError
from a_toolbox.runtime import Runtime
from a_toolbox.workspace import Workspace


def test_image_bounds_and_no_enlargement(service):
    opts = replace(
        service.settings, limits=replace(service.settings.limits, max_pixels=100)
    )
    with pytest.raises(ToolError) as err:
        invoke(
            Runtime(opts, service.registry),
            "image_resize",
            path="alpha.png",
            max_edge_px=64,
        )
    assert err.value.code == "size_limit"
    result = invoke(service, "image_resize", path="alpha.png", max_edge_px=10000)
    with Image.open(service.workspace.root / result["output"]["path"]) as output:
        assert output.size == (1200, 600)


def test_workspace_recovers_only_ended_jobs(tmp_path):
    root = Workspace(tmp_path)
    (tmp_path / "source.txt").write_text("ok")
    with root.job("source.txt", 10) as active:
        abandoned = active.folder.parent / uuid.uuid4().hex
        abandoned.mkdir()
        (abandoned / "active.lock").touch()
        with Workspace(tmp_path).job("source.txt", 10):
            assert active.source.read_text() == "ok"
            assert not abandoned.exists()
