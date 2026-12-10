import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import invoke, require
from PIL import Image
from pypdf import PdfWriter

from a_toolbox.contracts import ToolError, WorkerContext
from a_toolbox.providers import inspection


def report(service, path):
    result = invoke(service, "asset_inspect", path=path)
    data = json.loads((service.workspace.root / result["output"]["path"]).read_bytes())
    assert data == result["properties"]
    return data, {row["tool"]: row for row in data["candidate_tasks"]}


def test_image_dimensions_alpha_and_observed_format(service):
    require(service, "image_convert")
    data, tasks = report(service, "alpha.png")
    assert data["format"] == "PNG" and data["transparent_pixels"]
    assert tasks["image_convert"]["requires"] == ["background"]
    assert tasks["image_convert"]["target_formats"] == ["jpeg"]
    root = service.workspace.root
    Image.new("LA", (2, 2), (127, 96)).save(root / "gray-alpha.png")
    gray, gray_tasks = report(service, "gray-alpha.png")
    assert gray["transparent_pixels"] and "image_convert" not in gray_tasks
    shutil.copy(root / "alpha.png", root / "wrong.jpg")
    with pytest.raises(ToolError, match="selected image format"):
        asyncio.run(service.call("asset_inspect", {"path": "wrong.jpg"}))


def test_movie_checks_real_stream_copy_profile(service):
    require(service, "video_convert")
    original = Path(__file__).parent / "fixtures/spoken/briefing.mp4"
    root = service.workspace.root
    shutil.copy(original, root / "talk.mp4")
    data, tasks = report(service, "talk.mp4")
    assert {s["codec_name"] for s in data["streams"]} == {"h264", "aac"}
    assert tasks["video_convert"]["target_formats"] == ["mov"]
    subprocess.run(
        [
            service.registry.engines["ffmpeg"],
            "-v",
            "error",
            "-i",
            str(original),
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-map",
            "0:a",
            "-c",
            "copy",
            str(root / "extra.mp4"),
        ],
        check=True,
        timeout=30,
    )
    data, tasks = report(service, "extra.mp4")
    assert (
        len(data["streams"]) == 3
        and "video_convert" not in tasks
        and "video_frame" in tasks
    )
    assert any(item["tool"] == "video_convert" for item in data["excluded_tasks"])


def test_pdf_and_office_are_independent_of_writer_for_inspection(service):
    doc = PdfWriter()
    doc.add_blank_page(width=100, height=100)
    doc.write(service.workspace.root / "page.pdf")
    data, tasks = report(service, "page.pdf")
    assert data["pages"] == 1 and "document_extract" in tasks
    for _ in range(250):
        doc.add_blank_page(width=100, height=100)
    doc.write(service.workspace.root / "long.pdf")
    data, tasks = report(service, "long.pdf")
    assert data["pages"] == 251 and "document_extract" not in tasks
    assert {row["code"] for row in data["excluded_tasks"]} == {"size_limit"}
    data, _ = report(service, "brief.odt")
    assert data["format"] == "ODT"


def test_media_inspection_without_ffprobe_has_actionable_error(tmp_path):
    with pytest.raises(ToolError) as error:
        inspection.run(
            "asset_inspect",
            tmp_path / "source.mp4",
            tmp_path / "out.json",
            {"available_tasks": {}},
            WorkerContext({}, {}, 10000, 20000),
        )
    assert error.value.code == "dependency_unavailable"
