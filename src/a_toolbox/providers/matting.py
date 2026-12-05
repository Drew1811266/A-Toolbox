"""Local alpha matting with the installed BiRefNet ONNX graph."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageChops

from a_toolbox import models
from a_toolbox.contracts import Product, ToolError


def rgba_pixels(image):
    if image.mode.startswith("I;16"):
        # Pillow clips a direct 16-bit grayscale to RGBA conversion at 255.
        values = np.asarray(image, dtype=np.uint32)
        gray = Image.fromarray(((values + 128) // 257).astype("uint8")).convert("RGBA")
        transparent = image.info.get("transparency")
        if isinstance(transparent, int):
            gray.putalpha(
                Image.fromarray(np.where(values == transparent, 0, 255).astype("uint8"))
            )
        return gray
    return image.convert("RGBA")


def infer_alpha(rgba, path):
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(path), sess_options=options, providers=["CPUExecutionProvider"]
    )
    inp = session.get_inputs()[0]
    size = (inp.shape[3], inp.shape[2])
    small = rgba.resize(size, Image.Resampling.BILINEAR)
    rgb = Image.new("RGB", size, (127, 127, 127))
    rgb.paste(small.convert("RGB"), mask=small.getchannel("A"))
    if all(low == high for low, high in rgb.getextrema()):
        raise ToolError("no_foreground", "The image has no distinguishable foreground.")
    # The pinned graph takes normalized RGB and returns logits. See the model card in the evaluation.
    pixels = np.asarray(rgb, dtype=np.float32) / 255.0
    pixels -= np.array([0.485, 0.456, 0.406], dtype=np.float32)
    pixels /= np.array([0.229, 0.224, 0.225], dtype=np.float32)
    tensor = np.ascontiguousarray(pixels.transpose(2, 0, 1)[None])
    logits = session.run([session.get_outputs()[0].name], {inp.name: tensor})[0]
    if logits.shape != (1, 1, size[1], size[0]) or not np.isfinite(logits).all():
        raise ToolError(
            "invalid_output", "The image model returned an unreadable alpha mask."
        )
    alpha = 1.0 / (1.0 + np.exp(-np.clip(logits[0, 0].astype(np.float32), -50, 50)))
    return Image.fromarray(np.rint(alpha * 255).astype("uint8")).resize(
        rgba.size, Image.Resampling.BILINEAR
    )


def remove(image, output, context):
    name = models.MATTING_MODEL
    pack = models.PACKS[name]
    if not context.matting_model or not models.verified(
        Path(context.matting_model), pack
    ):
        raise ToolError(
            "dependency_unavailable",
            "The installed image model is missing or has changed.",
            f"Run a-toolbox models install {name}.",
        )
    rgba = rgba_pixels(image)
    original_alpha = rgba.getchannel("A")
    if original_alpha.getextrema()[1] == 0:
        raise ToolError("no_foreground", "The input image is fully transparent.")
    alpha = ImageChops.darker(original_alpha, infer_alpha(rgba, context.matting_model))
    if alpha.getextrema()[1] == 0:
        raise ToolError("no_foreground", "The image model found no visible foreground.")
    rgba.putalpha(alpha)
    profile = (
        image.info.get("icc_profile") if image.mode in ("RGB", "RGBA", "P") else None
    )
    rgba.info.clear()
    rgba.save(output, format="PNG", icc_profile=profile)
    with Image.open(output, formats=["PNG"]) as finished:
        finished.load()
        if finished.mode != "RGBA" or finished.size != rgba.size:
            raise ToolError(
                "invalid_output",
                "The cutout dimensions or color format could not be verified.",
            )
        restored = finished.getchannel("A")
        if ImageChops.difference(restored, alpha).getbbox() is not None:
            raise ToolError(
                "invalid_output", "The exported alpha channel could not be verified."
            )
        counts = restored.histogram()
    return Product(
        {
            "width_px": rgba.width,
            "height_px": rgba.height,
            "transparent_pixels": counts[0],
            "partial_alpha_pixels": sum(counts[1:255]),
            "model": name,
            "model_revision": pack.revision,
            "model_sha256": pack.sha256,
        },
        "ONNX Runtime",
        ort.__version__,
    )
