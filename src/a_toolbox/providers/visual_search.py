"""Offline SigLIP 2 ranking of still images and timestamped local video frames."""

import math
import re
import shutil
import subprocess
import tempfile
import zipfile
from fractions import Fraction
from pathlib import Path

from a_toolbox import models
from a_toolbox.contracts import ToolError

IMAGE_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
VISUAL_SUFFIXES = frozenset({*IMAGE_FORMATS, ".mp4"})
MAX_SAMPLES = 128
FRAMES_PER_MOVIE = 8


def movie_frames(path, folder, ctx):
    from .media import video_stream
    from .media_conversion import file_input, probe

    if not all(name in ctx.engines for name in ("ffmpeg", "ffprobe")):
        raise ToolError(
            "dependency_unavailable",
            "Configure FFmpeg and ffprobe for visual video search.",
        )
    info = probe(
        ctx,
        path,
        "mov",
        "stream=index,codec_type,codec_name,width,height,time_base,duration_ts:"
        "stream_disposition=attached_pic",
    )
    track = video_stream(info.get("streams", []), ctx.max_pixels)
    try:
        base = Fraction(track["time_base"])
        duration = int(track["duration_ts"]) * base
        if duration <= 0:
            raise ValueError
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise ToolError(
            "unsupported_format", "A timed H.264 track is required for visual search."
        ) from exc
    step = max(1.0, float(duration) / FRAMES_PER_MOVIE)
    # Record the source ticks separately from image numbering, including for long and VFR movies.
    vf = (
        f"settb={base.numerator}/{base.denominator},setpts=PTS-STARTPTS,"
        f"select='isnan(prev_selected_t)+gt(floor(t/{step:.9f}),floor(prev_selected_t/{step:.9f}))',"
        "scale=224:224:flags=bilinear,setsar=1,metadata=mode=add:key=atbx.sample:value=1,"
        "metadata=mode=print:key=atbx.sample:file=frame-times.txt"
    )
    cmd = [
        ctx.engines["ffmpeg"],
        "-nostdin",
        "-v",
        "error",
        *file_input("mov"),
        "-i",
        str(path),
        "-map",
        f"0:{track['index']}",
        "-an",
        "-vf",
        vf,
        "-fps_mode",
        "passthrough",
        "-frames:v",
        str(FRAMES_PER_MOVIE),
        "-threads:v",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2",
        str(folder / "frame-%03d.png"),
    ]
    result = subprocess.run(
        cmd,
        cwd=folder,
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    frames = sorted(folder.glob("frame-*.png"))
    if result.returncode or not frames:
        raise ToolError("invalid_file", "FFmpeg could not sample video frames.")
    trace = (folder / "frame-times.txt").read_text(encoding="ascii")
    ticks = [
        int(t)
        for t in re.findall(
            r"^frame:\d+\s+pts:\s*(-?\d+)\s+pts_time:", trace, re.MULTILINE
        )
    ]
    if (
        len(ticks) < len(frames)
        or not ticks
        or ticks[0] != 0
        or ticks != sorted(set(ticks))
    ):
        raise ToolError(
            "invalid_output",
            "The sampled frames could not be matched to their playback times.",
        )
    return [
        (file, float(tick * base * 1000))
        for file, tick in zip(frames, ticks[: len(frames)], strict=True)
    ]


def score_image(path, fmt, model, ids, ctx):
    import numpy as np
    from PIL import Image, ImageOps

    try:
        with Image.open(path, formats=[fmt]) as image:
            if image.width * image.height > ctx.max_pixels:
                raise ToolError(
                    "size_limit", "An image exceeds the configured pixel limit."
                )
            if getattr(image, "n_frames", 1) != 1:
                raise ToolError(
                    "unsupported_format", "Visual search requires a still image."
                )
            thumb = (
                ImageOps.exif_transpose(image)
                .convert("RGB")
                .resize((224, 224), Image.Resampling.BILINEAR)
            )
            pixels = np.asarray(thumb, dtype=np.float32).transpose(2, 0, 1)[None, ...]
    except Image.DecompressionBombError as exc:
        raise ToolError("size_limit", "An image exceeds the safe pixel limit.") from exc
    except (OSError, SyntaxError, ValueError) as exc:
        raise ToolError(
            "invalid_file", "Visual search could not read an image."
        ) from exc
    (scores,) = model.run(
        ["logits_per_image"], {"input_ids": ids, "pixel_values": pixels / 127.5 - 1.0}
    )
    score = float(scores.item())
    if not math.isfinite(score):
        raise ToolError(
            "invalid_output", "The visual encoder returned an invalid similarity score."
        )
    return round(score, 6)


def search(source, query, source_prefix, limit, ctx):
    if not ctx.visual_model:
        raise ToolError(
            "dependency_unavailable",
            "Visual search needs a local model.",
            "Install the visual extra and run a-toolbox models install siglip2-base-int8.",
        )
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        raise ToolError("dependency_unavailable", "Install the visual extra.") from exc
    pack = models.PACKS[models.VISUAL_MODEL]
    paths = sorted(
        path
        for path in source.rglob("*")
        if path.suffix.lower() in VISUAL_SUFFIXES and path.is_file()
    )
    if not paths:
        return [], []
    if len(paths) > MAX_SAMPLES:
        raise ToolError(
            "size_limit",
            "Choose a smaller folder for visual search (128 images or sampled frames).",
        )
    with tempfile.TemporaryDirectory(dir=source.parent, prefix="vision-") as temp:
        scratch = Path(temp)
        graph = scratch / "model.onnx"
        with Path(ctx.visual_model).open("rb") as stream:
            if not models.matches_file(stream, pack):
                raise ToolError(
                    "dependency_unavailable", "The installed visual model has changed."
                )
            with zipfile.ZipFile(stream) as archive:
                tokenizer = Tokenizer.from_buffer(archive.read("tokenizer.json"))
                with (
                    archive.open("onnx/model_int8.onnx") as member,
                    graph.open("wb") as dest,
                ):
                    shutil.copyfileobj(member, dest, length=1024 * 1024)
        tokenizer.enable_truncation(max_length=64)
        ids = np.asarray([tokenizer.encode(query.lower()).ids], dtype=np.int64)
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        model = ort.InferenceSession(
            str(graph), sess_options=options, providers=["CPUExecutionProvider"]
        )
        hits, skipped = [], []
        for idx, path in enumerate(paths):
            display = (Path(source_prefix) / path.relative_to(source)).as_posix()
            try:
                if path.suffix.lower() == ".mp4":
                    directory = scratch / str(idx)
                    directory.mkdir()
                    samples = movie_frames(path, directory, ctx)
                else:
                    samples = [(path, None)]
                if len(hits) + len(samples) > MAX_SAMPLES:
                    raise ToolError(
                        "size_limit",
                        "Choose a smaller folder for visual search (128 images or sampled frames).",
                    )
                for sample, stamp in samples:
                    score = score_image(
                        sample, IMAGE_FORMATS[sample.suffix.lower()], model, ids, ctx
                    )
                    hit = {"path": display, "mode": "visual", "score": score}
                    if stamp is not None:
                        hit["start_ms"] = stamp
                    hits.append(hit)
            except ToolError as exc:
                if exc.code not in ("invalid_file", "unsupported_format"):
                    raise
                skipped.append({"path": display, "code": exc.code})
        ranked = sorted(
            hits, key=lambda hit: (-hit["score"], hit["path"], hit.get("start_ms", 0))
        )
        return ranked[:limit], skipped
