import subprocess
import sys

import pytest

from a_toolbox.contracts import ToolError
from a_toolbox.workspace import Workspace


def test_handoff_repeats_and_failures(tmp_path):
    root = Workspace(tmp_path)
    original = tmp_path / "访谈 photo.png"
    original.write_bytes(b"source")
    other = tmp_path / "second" / original.name
    other.parent.mkdir()
    other.write_bytes(b"second source")
    results = []
    for source in (original, other, original):
        with root.job(source.relative_to(tmp_path).as_posix(), max_input=100) as job:
            assert job.source.read_bytes() == source.read_bytes()
            output = job.output_dir / original.name
            output.write_bytes(b"verified")
            results.append(job.publish(output, 100))
    assert len(set(results)) == 3
    assert Workspace(tmp_path).source_path(results[0]).read_bytes() == b"verified"
    assert original.read_bytes() == b"source"
    assert other.read_bytes() == b"second source"
    with pytest.raises(RuntimeError), root.job(original.name, max_input=100) as job:
        (job.output_dir / "partial.png").write_bytes(b"partial")
        raise RuntimeError("interrupted")
    assert not list((tmp_path / "exports").rglob("partial.png"))


def test_invalid_source_and_output(tmp_path):
    root = Workspace(tmp_path)
    (tmp_path / "source.png").write_bytes(b"12345")
    for path in ("../outside.png", str(tmp_path / "source.png")):
        with pytest.raises(ToolError):
            root.source_path(path)
    with pytest.raises(ToolError, match="size"), root.job("source.png", max_input=3):
        pass
    with root.job("source.png", max_input=10) as job, pytest.raises(ToolError):
        job.publish(tmp_path / "source.png", 30)


def test_redirected_export_directory(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "source.txt").write_text("hello")
    other = tmp_path / "other"
    other.mkdir()
    link = root / "exports"
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/d", "/c", "mklink", "/J", str(link), str(other)],
            check=True,
            capture_output=True,
        )
    else:
        link.symlink_to(other, target_is_directory=True)
    with pytest.raises(ToolError), Workspace(root).job("source.txt", max_input=100):
        pass
    assert list(other.iterdir()) == []
    (other / "external.txt").write_text("external")
    with pytest.raises(ToolError) as error:
        Workspace(root).source_path("exports/external.txt")
    assert error.value.code == "outside_workspace"
