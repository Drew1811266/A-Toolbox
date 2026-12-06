"""Verified still JPEG and PNG conversion using the image extra."""

from io import BytesIO
from struct import pack, unpack

from PIL import ExifTags, Image, ImageChops, ImageCms, JpegImagePlugin, __version__

from a_toolbox.contracts import Product, ToolError
from a_toolbox.routes import image_metadata_summary

PNG_SRGB_DECLARATIONS = {
    b"gAMA": (pack(">I", 45455), pack(">I", 45454)),
    b"cHRM": (pack(">8I", 31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000),),
    b"sRGB": tuple(bytes((intent,)) for intent in range(4)),
    b"cICP": (bytes((1, 13, 0, 1)),),  # BT.709 primaries, sRGB transfer, full-range RGB
    b"mDCV": (),  # HDR mastering display and content light levels are unqualified.
    b"cLLI": (),
}


def check_png(source):
    with source.open("rb") as stream:
        # Pillow presents 2/4-bit gray and 16-bit truecolor as L/RGB after decoding.
        header = stream.read(33)
        if len(header) != 33 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
            raise ToolError("invalid_file", "The PNG image header is invalid.")
        if header[24] != 8:
            raise ToolError("unsupported_format", "Supply a PNG with 8-bit samples.")
        # Some Pillow builds discard cICP and HDR chunks. Seek over pixel data and
        # inspect only the fixed-size color declarations so they cannot be lost.
        while len(chunk := stream.read(8)) == 8:
            length, kind = unpack(">I4s", chunk)
            if kind == b"IEND":
                if length == 0 and len(stream.read(4)) == 4:
                    return
                break
            if kind in PNG_SRGB_DECLARATIONS:
                if (
                    length > 32
                    or stream.read(length) not in PNG_SRGB_DECLARATIONS[kind]
                ):
                    raise ToolError(
                        "unsupported_format",
                        "The PNG declares a color space outside the qualified sRGB profile.",
                        "Supply an 8-bit sRGB image.",
                    )
                stream.seek(4, 1)  # CRC
            else:
                stream.seek(length + 4, 1)
    raise ToolError("invalid_file", "The PNG image is incomplete.")


def check_exif_color(image):
    exif = image.getexif()
    camera = exif.get_ifd(ExifTags.IFD.Exif)
    spaces = [
        directory[ExifTags.Base.ColorSpace]
        for directory in (exif, camera)
        if ExifTags.Base.ColorSpace in directory
    ]
    index = None
    if ExifTags.IFD.Interop in camera:
        index = exif.get_ifd(ExifTags.IFD.Interop).get(ExifTags.Base.InteropIndex)
    # DCF R03 declares Adobe RGB even when EXIF labels the pixels "uncalibrated".
    # An uncalibrated tag alone needs another declaration (DCF R98 or a verified ICC).
    if (
        index not in (None, "R98")
        or any(space not in (1, 65535) for space in spaces)
        or (65535 in spaces and index != "R98" and not image.info.get("icc_profile"))
    ):
        raise ToolError(
            "unsupported_format",
            "The EXIF color declarations are outside the qualified sRGB profile.",
            "Supply an 8-bit sRGB image.",
        )


def check_source(image, source):
    if image.format not in ("JPEG", "PNG") or image.mode not in ("L", "RGB", "RGBA"):
        raise ToolError(
            "unsupported_format", "Supply an 8-bit grayscale, RGB or RGBA still image."
        )
    if image.format == "PNG":
        check_png(source)
        if image.get_format_mimetype() == "image/apng":
            raise ToolError("unsupported_format", "Supply a still JPEG or PNG.")
    elif "mp" in image.info:
        # Pillow can expose only the SDR base of an MPF JPEG with an HDR gain map.
        raise ToolError("unsupported_format", "Supply a single-image SDR JPEG.")
    check_exif_color(image)


def srgb_compatible(profile):
    reference = ImageCms.createProfile("sRGB")
    candidate = profile.profile
    if (
        candidate.xcolor_space != "RGB "
        or candidate.connection_space != "XYZ "
        or candidate.device_class not in ("mntr", "scnr", "spac")
        or not candidate.is_matrix_shaper
    ):
        return False
    # Check the D50-adapted colorants, then exercise every possible 8-bit channel
    # value through LittleCMS. Profile names can describe unrelated primaries or TRCs.
    for tag in ("red_colorant", "green_colorant", "blue_colorant"):
        colorant = getattr(candidate, tag)
        if colorant is None or any(
            abs(a - b) > 0.002 for a, b in zip(colorant[0], getattr(reference, tag)[0])
        ):
            return False
    ramp = Image.frombytes("L", (256, 1), bytes(range(256))).convert("RGB")
    converted = ImageCms.profileToProfile(
        ramp, profile, reference, renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC
    )
    return all(
        high <= 1 for _, high in ImageChops.difference(ramp, converted).getextrema()
    )


def compatible_icc(image):
    if "icc_profile" not in image.info:
        return None
    data = image.info["icc_profile"]
    if (
        image.mode in ("RGB", "RGBA")
        and isinstance(data, bytes)
        and len(data) >= 132
        and int.from_bytes(data[:4], "big") == len(data)
    ):
        try:
            if srgb_compatible(ImageCms.ImageCmsProfile(BytesIO(data))):
                return data
        except ImportError as exc:
            raise ToolError(
                "dependency_unavailable",
                "Checking an embedded ICC profile requires a Pillow build with LittleCMS.",
            ) from exc
        except (OSError, ValueError, ImageCms.PyCMSError):
            pass
    raise ToolError(
        "unsupported_format",
        "The embedded ICC profile is invalid or outside the qualified sRGB profile.",
        "Supply an 8-bit sRGB image with a compatible profile.",
    )


def jpeg_pixels(image, background):
    if image.mode != "RGBA" and "transparency" not in image.info:
        return image, None
    # Conversion to RGBA expands PNG tRNS keys in both grayscale and truecolor.
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    alpha = rgba.getchannel("A")
    if alpha.getextrema()[0] == 255:
        return (rgba.convert("RGB") if image.mode == "RGBA" else image), None
    if background is None:
        raise ToolError(
            "invalid_arguments",
            "Transparent pixels require a background color for JPEG.",
            "Supply background as #RRGGBB or keep the source PNG to retain transparency.",
        )
    pixels = Image.new("RGB", image.size, background)
    pixels.paste(rgba, mask=alpha)
    return pixels, background


def verify_output(output, target, pixels, icc):
    error = ToolError("invalid_output", "The exported image could not be verified.")
    try:
        with Image.open(output, formats=[target.upper()]) as decoded:
            if (
                decoded.format != target.upper()
                or decoded.size != pixels.size
                or decoded.mode != pixels.mode
                or getattr(decoded, "n_frames", 1) != 1
            ):
                raise error
            decoded.load()
            if (
                decoded.info.get("icc_profile") != icc
                or decoded.getexif()
                or decoded.info.keys() & {"xmp", "comment"}
                or getattr(decoded, "text", {})
            ):
                raise error
            if target == "png":
                # Compare narrow strips to avoid a second full-size decoded byte string.
                for top in range(0, pixels.height, 64):
                    box = (0, top, pixels.width, min(top + 64, pixels.height))
                    if decoded.crop(box).tobytes() != pixels.crop(box).tobytes():
                        raise error
            elif decoded.mode == "RGB" and JpegImagePlugin.get_sampling(decoded) != 0:
                raise error
    except (OSError, ValueError, SyntaxError) as exc:
        raise error from exc


def convert(image, source_format, output, arguments, context):
    target = arguments["target_format"]
    icc = compatible_icc(image)
    pixels, background = image, None
    options = {}
    if target == "jpeg":
        pixels, background = jpeg_pixels(image, arguments.get("background"))
        options = {"quality": 90, "subsampling": 0}
    # Pillow may otherwise reuse input metadata, including a private JPEG comment.
    pixels.info.clear()
    pixels.save(output, format=target.upper(), icc_profile=icc, **options)
    if output.stat().st_size > context.max_output_bytes:
        raise ToolError("size_limit", "The export exceeds the output size limit.")
    verify_output(output, target, pixels, icc)
    properties = {
        "source_format": source_format,
        "target_format": target,
        "width_px": pixels.width,
        "height_px": pixels.height,
        "profile": "jpeg-q90-444" if target == "jpeg" else "png-8bit",
        "icc_profile": "preserved" if icc else "absent",
        "metadata": image_metadata_summary(source_format, include_icc=bool(icc)),
    }
    if background is not None:
        properties["background"] = background
    return Product(properties, "Pillow", __version__)
