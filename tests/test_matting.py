import hashlib
import shutil
from dataclasses import replace

import pytest
from conftest import ROOT, invoke, require
from PIL import Image, ImageChops, ImageDraw, ImageStat

from a_toolbox import models
from a_toolbox.contracts import ToolError
from a_toolbox.registry import Registry
from a_toolbox.runtime import Runtime

MUG = ROOT / "tests/fixtures/matting/mug.jpg"
REFERENCE = MUG.with_name("mug-alpha.png")
TOOL = "image_remove_background"


def test_product_cutout_and_resize(service):
    path = service.workspace.root / "mug.jpg"
    shutil.copyfile(MUG, path)
    original = hashlib.sha256(path.read_bytes()).digest()
    result = invoke(service, TOOL, path=path.name)
    assert result["output"]["mime_type"] == "image/png"
    assert result["engine"]["name"] == "ONNX Runtime"
    props = result["properties"]
    assert props["model"] == models.MATTING_MODEL
    assert props["model_sha256"] == models.PACKS[models.MATTING_MODEL].sha256
    assert (props["width_px"], props["height_px"]) == (640, 512)
    with (
        Image.open(service.workspace.root / result["output"]["path"]) as cut,
        Image.open(REFERENCE) as ref,
    ):
        assert cut.mode == "RGBA" and cut.size == ref.size
        alpha = cut.getchannel("A")
        assert (
            alpha.getpixel((8, 8)) < 5 and alpha.getpixel((472, 231)) < 12
        )  # Open handle.
        assert alpha.getpixel((250, 210)) > 245
        counts = alpha.histogram()
        assert props["partial_alpha_pixels"] == sum(counts[1:255]) > 0
        assert props["transparent_pixels"] == counts[0] > 0
        assert ImageStat.Stat(ImageChops.difference(alpha, ref)).mean[0] < 8
    resized = invoke(
        service, "image_resize", path=result["output"]["path"], max_edge_px=320
    )
    with Image.open(service.workspace.root / resized["output"]["path"]) as small:
        assert small.size == (320, 256) and small.getpixel((236, 115))[3] < 16
    assert hashlib.sha256(path.read_bytes()).digest() == original


def test_oriented_jpeg(service):
    require(service, TOOL)
    path = service.workspace.root / "rotated.jpg"
    with Image.open(MUG) as image:
        rotated = image.transpose(Image.Transpose.ROTATE_90)
        exif = Image.Exif()
        exif[274] = 6
        rotated.save(path, quality=94, exif=exif)
    result = invoke(service, TOOL, path=path.name)
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        assert image.size == (640, 512) and image.getexif().get(274, 1) == 1
        assert (
            image.getpixel((250, 210))[3] > 245 and image.getpixel((472, 231))[3] < 12
        )


def test_existing_alpha_is_an_upper_bound(service):
    require(service, TOOL)
    path = service.workspace.root / "partially-transparent.png"
    with Image.open(MUG) as rgb:
        rgba = rgb.convert("RGBA")
    alpha = Image.new("L", rgba.size, 255)
    draw = ImageDraw.Draw(alpha)
    draw.rectangle((190, 170, 221, 198), fill=83)
    draw.rectangle((223, 170, 245, 198), fill=0)
    rgba.putalpha(alpha)
    rgba.save(path)
    result = invoke(service, TOOL, path=path.name)
    with Image.open(service.workspace.root / result["output"]["path"]) as cut:
        updated = cut.getchannel("A")
        assert ImageChops.subtract(updated, alpha).getbbox() is None
        assert updated.getpixel((200, 182)) == 83 and updated.getpixel((230, 182)) == 0
        assert cut.getpixel((200, 182))[:3] == rgba.getpixel((200, 182))[:3]


@pytest.mark.parametrize(
    "kind,code",
    [
        ("transparent", "no_foreground"),
        ("solid", "no_foreground"),
        ("animated", "unsupported_format"),
        ("bad", "invalid_file"),
    ],
)
def test_unusable_inputs_never_publish(service, kind, code):
    require(service, TOOL)
    path = service.workspace.root / "source.png"
    if kind == "bad":
        path.write_bytes(b"not an image")
    elif kind == "animated":
        Image.new("RGB", (40, 30), "red").save(
            path, save_all=True, append_images=[Image.new("RGB", (40, 30), "blue")]
        )
    else:
        Image.new(
            "RGBA", (80, 60), (17, 27, 37, 0 if kind == "transparent" else 255)
        ).save(path)
    with pytest.raises(ToolError) as error:
        invoke(service, TOOL, path=path.name)
    assert error.value.code == code
    assert not list((service.workspace.root / "exports").glob("*/source.png"))


def test_limits_and_changed_weights(service, monkeypatch):
    require(service, TOOL)
    path = service.workspace.root / "mug.jpg"
    shutil.copyfile(MUG, path)
    small = replace(
        service.settings, limits=replace(service.settings.limits, max_pixels=500)
    )
    with pytest.raises(ToolError) as error:
        invoke(Runtime(small, service.registry), TOOL, path=path.name)
    assert error.value.code == "size_limit"
    monkeypatch.setattr(
        service.registry, "matting_model", service.workspace.root / "missing.onnx"
    )
    with pytest.raises(ToolError) as error:
        invoke(service, TOOL, path=path.name)
    assert error.value.code == "dependency_unavailable"
    assert not list((service.workspace.root / "exports").glob("*/mug.png"))


def test_native_matting_import_failure_preserves_resize(
    settings, monkeypatch, tmp_path
):
    fake = tmp_path / "onnxruntime"
    fake.mkdir()
    (fake / "__init__.py").write_text('raise ImportError("native module unavailable")')
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(models, "verified", lambda *args: True)
    registry = Registry(replace(settings, enabled=frozenset({"image"})))
    assert TOOL not in registry.ready and "image_resize" in registry.ready
    assert "matting extra" in next(r.hint for r in registry.rows if r.task.name == TOOL)


def test_16_bit_grayscale_and_transparency():
    np = pytest.importorskip("numpy")
    pytest.importorskip("onnxruntime")
    from a_toolbox.providers.matting import rgba_pixels

    image = Image.fromarray(np.array([[0, 32768, 65535]], dtype=np.uint16))
    image.info["transparency"] = 32768
    rgba = rgba_pixels(image)
    assert [rgba.getpixel((x, 0)) for x in range(3)] == [
        (0, 0, 0, 255),
        (128, 128, 128, 0),
        (255, 255, 255, 255),
    ]
