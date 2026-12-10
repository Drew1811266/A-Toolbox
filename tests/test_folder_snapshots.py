import asyncio
from pathlib import Path

import pytest

from a_toolbox.config import Settings
from a_toolbox.contracts import ToolError
from a_toolbox.workspace import STAGING, Workspace


def snapshot(root, selected=".", budget=200):
    async def read():
        async with Workspace(root).prepare(
            selected, budget, folder_extensions={".srt", ".txt"}
        ) as job:
            return {
                p.relative_to(job.source).as_posix(): p.read_bytes()
                for p in job.source.rglob("*")
                if p.is_file()
            }

    return asyncio.run(read())


def test_snapshot_ignores_generated_and_hidden_descendants(tmp_path):
    keep = tmp_path / "show" / "captions.srt"
    keep.parent.mkdir()
    keep.write_bytes(b"one")
    (keep.parent / "movie.mp4").write_bytes(b"large" * 100)
    hidden = keep.parent / ".private"
    hidden.mkdir()
    (hidden / "other.txt").write_text("two")
    export = tmp_path / "exports" / "done"
    export.mkdir(parents=True)
    (export / "previous.srt").write_bytes(b"another")
    assert snapshot(tmp_path) == {"show/captions.srt": b"one"}
    assert snapshot(tmp_path, "exports") == {"done/previous.srt": b"another"}
    assert not list(
        (tmp_path / "exports").glob(STAGING + "/????????????????????????????????")
    )


@pytest.mark.parametrize(
    "entry", ["../outside", "/outside", "C:/outside", "exports/" + STAGING]
)
def test_explicit_folder_must_be_in_workspace(tmp_path, entry):
    with pytest.raises(ToolError) as error:
        snapshot(tmp_path, entry)
    assert error.value.code == "outside_workspace"


def test_snapshot_refuses_oversized_collection_as_a_whole(tmp_path):
    for name in ("first.txt", "second.txt"):
        (tmp_path / name).write_bytes(b"12345")
    with pytest.raises(ToolError) as error:
        snapshot(tmp_path, budget=9)
    assert error.value.code == "size_limit"
    assert [p.name for p in (tmp_path / "exports").iterdir()] == [STAGING]


def test_folder_symlinks_do_not_expand_scope(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "document.txt").write_text("outside")
    try:
        (workspace / "linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is unavailable.")
    assert snapshot(workspace) == {}
    with pytest.raises(ToolError) as error:
        snapshot(workspace, "linked")
    assert error.value.code == "outside_workspace"


def test_existing_timeout_is_respected_for_subtitles(tmp_path):
    config = tmp_path / "operator.toml"
    for text, expected in (
        ("", 900),
        ("timeout_seconds=3.5", 3.5),
        ("timeout_seconds=3.5\nsubtitle_timeout_seconds=20", 20),
    ):
        config.write_text("[limits]\n" + text)
        assert (
            Settings.load(Path(tmp_path), config).limits.subtitle_timeout_seconds
            == expected
        )
