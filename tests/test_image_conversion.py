import hashlib
import struct
import zlib
from dataclasses import replace
from io import BytesIO

import pytest
from conftest import invoke, require
from PIL import (
    ExifTags,
    Image,
    ImageChops,
    ImageCms,
    ImageOps,
    ImageStat,
    JpegImagePlugin,
    PngImagePlugin,
)

from a_toolbox.contracts import ToolError
from a_toolbox.runtime import Runtime


@pytest.fixture(autouse=True)
def require_image_conversion(service):
    require(service, "image_convert")


def convert(service, path, target, **options):
    return invoke(service, "image_convert", path=path, target_format=target, **options)


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


def assert_rejected(service, source, target, code, **options):
    before = digest(source)
    with pytest.raises(ToolError) as failure:
        convert(service, source.name, target, **options)
    assert failure.value.code == code
    assert digest(source) == before
    assert not list((service.workspace.root / "exports").glob("[0-9a-f]*"))
    return failure.value


def test_portrait_preserves_oriented_pixels_and_source(service):
    root = service.workspace.root
    source = root / "portrait.jpg"
    before = digest(source)
    result = convert(service, source.name, "png")
    output = root / result["output"]["path"]
    assert digest(source) == before
    assert output.suffix == ".png"
    assert result["output"]["mime_type"] == "image/png"
    assert result["output"]["bytes"] == output.stat().st_size
    assert result["properties"]["source_format"] == "jpeg"
    assert result["properties"]["target_format"] == "png"
    assert result["properties"]["width_px"] == 3000
    assert result["properties"]["height_px"] == 4000
    with Image.open(source) as original, Image.open(output) as image:
        assert image.format == "PNG" and image.size == (3000, 4000)
        assert not image.getexif()
        assert image.tobytes() == ImageOps.exif_transpose(original).tobytes()


def test_transparent_png_to_jpeg_obeys_matte_and_encoding_profile(service):
    root = service.workspace.root
    source = root / "alpha.png"
    before = digest(source)
    with pytest.raises(ToolError) as missing:
        convert(service, source.name, "jpeg")
    assert missing.value.code == "invalid_arguments" and missing.value.hint
    result = convert(service, source.name, "jpeg", background="#ffffff")
    output = root / result["output"]["path"]
    assert digest(source) == before
    assert output.suffix == ".jpg" and result["output"]["mime_type"] == "image/jpeg"
    assert result["properties"]["profile"] == "jpeg-q90-444"
    assert result["properties"]["background"] == "#ffffff"
    with Image.open(source) as original, Image.open(output) as image:
        reference = Image.new("RGB", original.size, "white")
        reference.paste(original, mask=original.getchannel("A"))
        assert image.format == "JPEG" and image.size == original.size
        assert JpegImagePlugin.get_sampling(image) == 0
        assert max(ImageStat.Stat(ImageChops.difference(reference, image)).mean) <= 2


@pytest.mark.parametrize("mode,key", [("L", 64), ("RGB", (10, 20, 30))])
@pytest.mark.parametrize("uses_key", [True, False])
def test_png_transparency_key_depends_on_actual_pixels(service, mode, key, uses_key):
    source = service.workspace.root / "key.png"
    opaque = 120 if mode == "L" else (24, 48, 72)
    Image.new(mode, (16, 16), key if uses_key else opaque).save(
        source, transparency=key
    )
    if uses_key:
        error = assert_rejected(service, source, "jpeg", "invalid_arguments")
        assert "background" in (error.message + (error.hint or "")).lower()
        result = convert(service, source.name, "jpeg", background="#3080c8")
        expected = (48, 128, 200)
    else:
        result = convert(service, source.name, "jpeg")
        expected = (120, 120, 120) if mode == "L" else opaque
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        color = image.convert("RGB").getpixel((8, 8))
        assert max(abs(a - b) for a, b in zip(color, expected)) <= 2


def test_fully_opaque_rgba_exports_without_matte(service):
    source = service.workspace.root / "opaque.png"
    Image.new("RGBA", (16, 16), (33, 66, 99, 255)).save(source)
    result = convert(service, source.name, "jpeg")
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        assert (
            max(abs(a - b) for a, b in zip(image.getpixel((8, 8)), (33, 66, 99))) <= 2
        )


@pytest.mark.parametrize("suffix,target", [("JPEG", "png"), ("png", "jpeg")])
def test_compatible_icc_survives_with_private_fields_removed(service, suffix, target):
    source = service.workspace.root / f"tagged.{suffix}"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    icc = profile.tobytes()
    # Substitute same-length UTF-16 strings in the two ICC text tags. This keeps
    # both their offsets and the color data intact while adding identifiable credits.
    for original, credit in (
        (profile.profile.profile_description, "Client A"),
        (profile.profile.copyright, "© Client A"),
    ):
        original_bytes = original.encode("utf-16be")
        assert original_bytes in icc and len(credit) <= len(original)
        icc = icc.replace(
            original_bytes, credit.ljust(len(original)).encode("utf-16be"), 1
        )
    artist = "Private photographer"
    note = "Private photo caption"
    xmp = '<x:xmpmeta xmlns:x="adobe:ns:meta/">Private XMP note</x:xmpmeta>'
    exif = Image.Exif()
    exif[274] = 8
    exif[315] = artist
    exif[34853] = {1: "N", 2: (12, 34, 56)}
    if suffix == "png":
        info = PngImagePlugin.PngInfo()
        info.add_text("Description", note)
        info.add_itxt("XML:com.adobe.xmp", xmp)
        options = {"pnginfo": info}
        text_field = "PNG text"
    else:
        options = {"comment": note.encode(), "xmp": xmp.encode()}
        text_field = "JPEG comments"
    Image.new("RGB", (24, 12), "navy").save(
        source, icc_profile=icc, exif=exif, **options
    )
    with Image.open(source) as original:
        original.load()
        tags = original.getexif()
        assert tags[315] == artist and tags.get_ifd(ExifTags.IFD.GPSInfo)[2] == (
            12,
            34,
            56,
        )
        if suffix == "png":
            assert (
                original.text["Description"] == note
                and original.text["XML:com.adobe.xmp"] == xmp
            )
        else:
            assert (
                original.info["comment"] == note.encode()
                and original.info["xmp"] == xmp.encode()
            )
    before = digest(source)
    result = convert(service, source.name, target)
    output = service.workspace.root / result["output"]["path"]
    assert digest(source) == before
    exported = output.read_bytes()
    assert all(value.encode() not in exported for value in (artist, note, xmp))
    with Image.open(output) as image:
        image.load()
        assert image.size == (12, 24)
        assert not image.getexif()
        assert image.info["icc_profile"] == icc
        saved_profile = ImageCms.ImageCmsProfile(
            BytesIO(image.info["icc_profile"])
        ).profile
        assert saved_profile.profile_description.rstrip() == "Client A"
        assert saved_profile.copyright.rstrip() == "© Client A"
        assert (
            not {"xmp", "comment", "XML:com.adobe.xmp", "Description"}
            & image.info.keys()
        )
    assert result["properties"]["icc_profile"] == "preserved"
    route = next(
        r
        for r in service.registry.ready["image_convert"].public()["routes"]
        if r["target"] == target
    )
    for statement in (result["properties"]["metadata"], route["losses"]):
        for field in (
            "EXIF",
            "GPS",
            "XMP",
            text_field,
            "ICC",
            "description",
            "copyright",
        ):
            assert field in statement


@pytest.mark.parametrize(
    "space,index,with_icc,accepted",
    [
        (65535, "R03", False, False),  # DCF Adobe RGB
        (2, None, False, False),  # EXIF Adobe RGB
        (1, "R03", True, False),  # Conflicting sRGB/Adobe RGB declarations
        (65535, None, False, False),  # Uncalibrated with no profile
        (1, "R98", False, True),
        (65535, None, True, True),
    ],
)
def test_camera_exif_color_space(service, space, index, with_icc, accepted):
    source = service.workspace.root / "camera.jpg"
    exif = Image.Exif()
    camera = {ExifTags.Base.ColorSpace: space}
    if index:
        camera[ExifTags.IFD.Interop] = {ExifTags.Base.InteropIndex: index}
    exif[ExifTags.IFD.Exif] = camera
    icc = (
        ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        if with_icc
        else None
    )
    Image.new("RGB", (8, 4), "green").save(source, exif=exif, icc_profile=icc)
    if not accepted:
        assert_rejected(service, source, "png", "unsupported_format")
        return
    result = convert(service, source.name, "png")
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        assert image.info.get("icc_profile") == icc
        assert not image.getexif()


@pytest.mark.parametrize("kind", ["malformed", "lab", "rgb-on-gray", "non-srgb-trc"])
def test_unqualified_embedded_profile_is_rejected(service, kind):
    source = service.workspace.root / "tagged.png"
    if kind == "malformed":
        icc = b"invalid ICC"
    else:
        icc = ImageCms.ImageCmsProfile(
            ImageCms.createProfile("LAB" if kind == "lab" else "sRGB")
        ).tobytes()
        if kind == "non-srgb-trc":
            # Replace the shared sRGB transfer curve with gamma 1. The file is still a
            # readable RGB matrix profile with the same human-readable description.
            curve = icc.index(b"rTRC", 132)
            offset = int.from_bytes(icc[curve + 4 : curve + 8], "big")
            icc = bytearray(icc)
            struct.pack_into(">H2xI", icc, offset + 8, 0, 65536)
            icc = bytes(icc)
    Image.new("L" if kind == "rgb-on-gray" else "RGB", (8, 8)).save(
        source, icc_profile=icc
    )
    assert_rejected(service, source, "jpeg", "unsupported_format")


def test_hdr_gain_map_jpeg_is_rejected_when_pillow_exposes_only_the_base_image(service):
    source = service.workspace.root / "gain-map.jpg"
    base = Image.new("RGB", (12, 8), "navy")
    gain = Image.new("L", (4, 4), 128)
    xmp = b'<rdf:Description xmlns:hdrgm="http://ns.adobe.com/hdr-gain-map/1.0/" hdrgm:Version="1.0"/>'
    base.save(source, format="MPO", save_all=True, append_images=[gain], xmp=xmp)
    assert_rejected(service, source, "png", "unsupported_format")


@pytest.mark.parametrize("suffix,mode", [("jpg", "CMYK"), ("png", "P"), ("png", "LA")])
def test_unqualified_color_modes_are_rejected(service, suffix, mode):
    source = service.workspace.root / f"colors.{suffix}"
    Image.new(mode, (8, 8)).save(source)
    assert_rejected(
        service, source, "jpeg" if suffix == "png" else "png", "unsupported_format"
    )


def png_chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


@pytest.mark.parametrize(
    "kind,data",
    [
        (b"gAMA", struct.pack(">I", 100000)),
        (
            b"cHRM",
            struct.pack(">8I", 31270, 32900, 68000, 32000, 26500, 69000, 15000, 6000),
        ),
        (b"cICP", bytes((9, 16, 0, 1))),
        (b"sRGB", bytes((4,))),
        (b"mDCV", bytes(24)),
    ],
)
def test_unqualified_png_color_declaration_is_rejected(service, kind, data):
    source = service.workspace.root / "color.png"
    Image.new("RGB", (8, 8), (20, 110, 240)).save(source)
    png = source.read_bytes()
    source.write_bytes(png[:33] + png_chunk(kind, data) + png[33:])
    assert_rejected(service, source, "jpeg", "unsupported_format")


def test_standard_srgb_png_declarations_remain_convertible(service):
    source = service.workspace.root / "srgb.png"
    Image.new("RGB", (8, 8), (20, 110, 240)).save(source)
    png = source.read_bytes()
    chunks = (
        png_chunk(b"gAMA", struct.pack(">I", 45455))
        + png_chunk(
            b"cHRM",
            struct.pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000),
        )
        + png_chunk(b"sRGB", bytes((1,)))
        + png_chunk(b"cICP", bytes((1, 13, 0, 1)))
    )
    source.write_bytes(png[:33] + chunks + png[33:])
    result = convert(service, source.name, "jpeg")
    with Image.open(service.workspace.root / result["output"]["path"]) as image:
        assert (
            max(abs(a - b) for a, b in zip(image.getpixel((1, 1)), (20, 110, 240))) <= 2
        )


@pytest.mark.parametrize(
    "depth,color,channels", [(2, 0, 1), (16, 0, 1), (16, 2, 3), (16, 6, 4)]
)
def test_png_original_sample_depth_is_checked_before_decode(
    service, depth, color, channels
):
    source = service.workspace.root / "depth.png"
    ihdr = struct.pack(">IIBBBBB", 1, 1, depth, color, 0, 0, 0)
    pixels = bytes(1 + (depth * channels + 7) // 8)
    source.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(pixels))
        + png_chunk(b"IEND", b"")
    )
    assert_rejected(service, source, "jpeg", "unsupported_format")


def test_apng_is_rejected_before_publishing_a_single_frame(service):
    source = service.workspace.root / "animated.png"
    first, second = (Image.new("RGB", (16, 16), color) for color in ("red", "navy"))
    first.save(source, save_all=True, append_images=[second], duration=10)
    assert_rejected(service, source, "jpeg", "unsupported_format")


@pytest.mark.parametrize("suffix,actual", [("jpg", "PNG"), ("png", "JPEG")])
def test_source_signature_must_match_route(service, suffix, actual):
    source = service.workspace.root / f"misnamed.{suffix}"
    Image.new("RGB", (16, 16)).save(source, format=actual)
    assert_rejected(
        service, source, "jpeg" if suffix == "png" else "png", "invalid_file"
    )


@pytest.mark.parametrize(
    "name,target,background",
    [("portrait.jpg", "png", "#ffcc00"), ("alpha.png", "jpeg", "white")],
)
def test_invalid_or_inapplicable_matte_is_an_argument_error(
    service, name, target, background
):
    assert_rejected(
        service,
        service.workspace.root / name,
        target,
        "invalid_arguments",
        background=background,
    )


@pytest.mark.parametrize("limit", ["max_pixels", "max_input_bytes", "max_output_bytes"])
def test_limits_do_not_publish_partial_images(service, limit):
    limits = replace(service.settings.limits, **{limit: 32})
    bounded = Runtime(replace(service.settings, limits=limits), service.registry)
    assert_rejected(
        bounded, service.workspace.root / "portrait.jpg", "png", "size_limit"
    )
