import asyncio
from pathlib import Path

import pytest

from a_toolbox.contracts import ToolError
from a_toolbox.workspace import Workspace


def snapshot(workspace, assets, budget=100):
    async def read():
        async with Workspace(workspace).prepare(
            "scene/main.htm", budget, assets=assets
        ) as job:
            directory = job.folder / "assets"
            return {
                p.relative_to(directory).as_posix(): p.read_bytes()
                for p in directory.rglob("*")
                if p.is_file()
            }

    return asyncio.run(read())


@pytest.fixture
def scene(tmp_path):
    folder = tmp_path / "scene"
    (folder / "drawing").mkdir(parents=True)
    (folder / "main.htm").write_bytes(b"html")
    (folder / "drawing/一 dot.js").write_bytes(b"script")
    (folder / "styles.css").write_bytes(b"style")
    (folder / "secret.js").write_bytes(b"unlisted")
    return tmp_path


def test_only_listed_files_are_snapshotted_under_combined_budget(scene):
    assets = ["drawing/一 dot.js", "styles.css"]
    assert snapshot(scene, assets, 15) == {
        "drawing/一 dot.js": b"script",
        "styles.css": b"style",
    }
    with pytest.raises(ToolError) as error:
        snapshot(scene, assets, 14)
    assert error.value.code == "size_limit"
    assert not list((scene / "exports/.a-toolbox-staging").glob("[0-9a-f]*"))
    assert snapshot(scene, ["styles.css"]) == {"styles.css": b"style"}


@pytest.mark.parametrize(
    "assets",
    [
        ["../other.js"],
        ["styles.css", "STYLES.CSS"],
        ["/scene/styles.css"],
        [r"drawing\a.js"],
        ["./styles.css"],
        ["drawing//x.js"],
        ["movie.mp4"],
        ["c:/styles.css"],
        ["reserved./a.js"],
        ["dir/nul.js"],
        ["a%2fb.js"],
        ["a?b.js"],
        ["never.js"] * 65,
    ],
)
def test_invalid_asset_names_are_rejected_before_copy(scene, assets):
    with pytest.raises(ToolError) as error:
        snapshot(scene, assets)
    assert error.value.code == "invalid_arguments"


def test_unavailable_asset_fails_without_an_export(scene):
    with pytest.raises(ToolError) as error:
        snapshot(scene, ["gone.js"])
    assert error.value.code == "file_not_found"
    assert not list((scene / "exports").glob("[0-9a-f]*"))


def test_resolved_asset_stays_in_scene_directory(scene, monkeypatch):
    workspace = Workspace(scene)
    outside = scene / "other.js"
    outside.write_text("other")
    normal = workspace.source_path
    monkeypatch.setattr(
        workspace,
        "source_path",
        lambda relative: (
            outside if Path(relative).name == "link.js" else normal(relative)
        ),
    )

    async def copy():
        async with workspace.prepare("scene/main.htm", 100, assets=["link.js"]):
            pytest.fail("A companion outside the scene was copied")

    with pytest.raises(ToolError) as error:
        asyncio.run(copy())
    assert error.value.code == "outside_workspace"


def test_timed_out_html_render_can_be_retried(service):
    from dataclasses import replace

    from conftest import require

    from a_toolbox.runtime import Runtime

    require(service, "html_render_video")
    scene = service.workspace.root / "loading.html"
    scene.write_text(
        "<script>window.renderFrame = () => new Promise(() => {});</script>"
    )
    options = replace(
        service.settings, limits=replace(service.settings.limits, timeout_seconds=2)
    )
    arguments = {
        "path": scene.name,
        "width": 64,
        "height": 64,
        "fps": 1,
        "duration_ms": 100,
    }
    with pytest.raises(ToolError) as error:
        asyncio.run(
            Runtime(options, service.registry).call("html_render_video", arguments)
        )
    assert error.value.code == "timeout"
    exports = service.workspace.root / "exports"
    assert not list(exports.glob("[0-9a-f]*"))
    assert not list((exports / ".a-toolbox-staging").glob("[0-9a-f]*"))
    scene.write_text("<main>Ready</main>")
    reply = asyncio.run(service.call("html_render_video", arguments))
    assert reply["properties"]["frame_count"] == 1
