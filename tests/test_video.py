import pytest
from conftest import invoke
from PIL import Image

from a_toolbox.contracts import ToolError


def marker(im):
    im = im.convert("RGB")
    return sum(
        1 << bit
        for bit in range(9)
        if im.getpixel(
            (round((9 + bit * 15) * im.width / 160), round(55 * im.height / 90))
        )[0]
        > 128
    )


@pytest.mark.parametrize(
    "source,requested,actual,number",
    [("numbered.mp4", 12000, 12000, 300), ("variable.mp4", 90, 200, 5)],
)
def test_frame_and_time(service, source, requested, actual, number):
    r = invoke(service, "video_frame", path=source, time_ms=requested)
    assert r["properties"]["actual_time_ms"] == actual
    with Image.open(service.workspace.root / r["output"]["path"]) as im:
        assert marker(im) == number


def test_past_final_frame(service):
    with pytest.raises(ToolError) as err:
        invoke(service, "video_frame", path="variable.mp4", time_ms=201)
    assert err.value.code == "invalid_range"
