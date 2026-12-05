import pytest
from conftest import invoke
from PIL import Image

from a_toolbox.contracts import ToolError


def test_orientation_and_alpha(service):
    result = invoke(service, "image_resize", path="portrait.jpg", max_edge_px=1600)
    assert result["properties"] == {"width_px": 1200, "height_px": 1600}
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        assert image.size == (1200, 1600)
        r, g, b = image.getpixel((1150, 50))
        assert r > 3 * g and r > 3 * b
        assert image.getexif().get(274, 1) == 1
    result = invoke(service, "image_resize", path="alpha.png", max_edge_px=640)
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        assert image.size == (640, 320)
        assert image.convert("RGBA").getpixel((0, 0))[3] == 0


def test_invalid_image_and_arguments(service):
    (service.workspace.root / "bad.jpg").write_bytes(b"not an image")
    with pytest.raises(ToolError) as err:
        invoke(service, "image_resize", path="bad.jpg", max_edge_px=640)
    assert err.value.code == "invalid_file"
    with pytest.raises(ToolError) as err:
        invoke(service, "image_resize", path="alpha.png", max_edge_px=0)
    assert err.value.code == "invalid_arguments"
