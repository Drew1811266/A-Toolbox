from PIL import Image, ImageOps, __version__

from a_toolbox.contracts import Product, ToolError


def read_still(source, max_pixels):
    expected = "PNG" if source.suffix == ".png" else "JPEG"
    try:
        with Image.open(source, formats=[expected]) as original:
            if original.width * original.height > max_pixels:
                raise ToolError(
                    "size_limit", "Image exceeds the configured pixel limit."
                )
            if getattr(original, "n_frames", 1) != 1:
                raise ToolError("unsupported_format", "Supply a still JPEG or PNG.")
            return ImageOps.exif_transpose(original)
    except Image.DecompressionBombError as exc:
        raise ToolError("size_limit", "Image exceeds the safe pixel limit.") from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise ToolError(
            "invalid_file", "Cannot decode this file as a still image."
        ) from exc


def run(operation, source, output, arguments, context):
    expected = "PNG" if source.suffix == ".png" else "JPEG"
    with read_still(source, context.max_pixels) as normalized:
        if operation == "image_remove_background":
            from .matting import remove

            return remove(normalized, output, context)
        try:
            limit = arguments["max_edge_px"]
            normalized.thumbnail((limit, limit), Image.Resampling.LANCZOS)
            normalized.save(output, format=expected)
            with Image.open(output, formats=[expected]) as finished:
                finished.load()
                props = {"width_px": finished.width, "height_px": finished.height}
        except (OSError, ValueError, SyntaxError) as exc:
            raise ToolError(
                "invalid_file", "Cannot decode this file as a still image."
            ) from exc
    return Product(props, "Pillow", __version__)
