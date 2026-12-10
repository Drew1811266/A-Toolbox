import subprocess

import pytest
from asset_workflow_fixtures import drawings
from conftest import invoke, require
from PIL import Image

from a_toolbox.contracts import WorkerContext
from a_toolbox.providers.visual_search import movie_frames


def test_visual_search_ranks_a_photo_and_reopenable_video_frame(service):
    require(service, "asset_search")
    require(service, "video_frame")
    if not service.registry.visual_model:
        pytest.skip("Install the visual extra and the verified SigLIP 2 pack.")
    folder = service.workspace.root / "gallery"
    folder.mkdir()
    images = drawings()
    for index, picture in enumerate(images):
        picture.save(folder / f"{index}.png")
    (folder / "damaged.png").write_bytes(b"bad image")
    subprocess.run(
        [
            service.registry.engines["ffmpeg"],
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            "320x240",
            "-framerate",
            "1",
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(folder / "clip.mp4"),
        ],
        input=b"".join(p.tobytes() * 2 for p in images),
        check=True,
        timeout=30,
    )
    result = invoke(
        service,
        "asset_search",
        path="gallery",
        mode="visual",
        query="a bright yellow suitcase with wheels",
    )
    matches = result["properties"]["matches"]
    assert result["properties"]["skipped_files"] == 1
    stills = [m for m in matches if m["path"].endswith("png")]
    frames = [m for m in matches if m["path"].endswith("mp4")]
    assert stills[0]["path"] == "gallery/1.png" and 2000 <= frames[0]["start_ms"] < 4000
    frame = invoke(
        service, "video_frame", path=frames[0]["path"], time_ms=frames[0]["start_ms"]
    )
    assert frame["properties"]["actual_time_ms"] == frames[0]["start_ms"]
    with Image.open(service.workspace.root / frame["output"]["path"]) as pic:
        r, g, b = pic.convert("RGB").getpixel((155, 110))
        assert r > 220 and g > 160 and b < 55


def test_sparse_long_movie_keeps_large_source_timestamp(service):
    require(service, "video_frame")
    root = service.workspace.root
    path = root / "sparse.mp4"
    subprocess.run(
        [
            service.registry.engines["ffmpeg"],
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=128x72:rate=1",
            "-frames:v",
            "2",
            "-vf",
            "setpts=3600*PTS",
            "-fps_mode",
            "passthrough",
            "-c:v",
            "libx264",
            str(path),
        ],
        check=True,
        timeout=30,
    )
    folder = root / "frames"
    folder.mkdir()
    ctx = WorkerContext(
        service.registry.engines, service.registry.versions, 1_000_000, 128 << 20
    )
    frames = movie_frames(path, folder, ctx)
    assert [stamp for _, stamp in frames] == [0, 3_600_000]
