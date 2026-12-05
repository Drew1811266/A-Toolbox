import hashlib

from conftest import invoke
from PIL import Image
from test_video import marker


def test_frame_into_image(service):
    video = service.workspace.root / "numbered.mp4"
    before = hashlib.sha256(video.read_bytes()).digest()
    frame = invoke(service, "video_frame", path=video.name, time_ms=12000)
    frame_path = service.workspace.root / frame["output"]["path"]
    pixels = hashlib.sha256(frame_path.read_bytes()).digest()
    resized = invoke(
        service, "image_resize", path=frame["output"]["path"], max_edge_px=640
    )
    assert resized["source"]["path"] == frame["output"]["path"]
    with Image.open(service.workspace.root / resized["output"]["path"]) as im:
        assert im.size == (640, 360) and marker(im) == 300
    assert pixels == hashlib.sha256(frame_path.read_bytes()).digest()
    assert before == hashlib.sha256(video.read_bytes()).digest()
