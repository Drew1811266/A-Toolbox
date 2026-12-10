"""Inspect the source snapshot and check installed routes against its observed properties."""

import json
from fractions import Fraction
from importlib.metadata import version as package_version

from a_toolbox.contracts import Product, ToolError
from a_toolbox.library_tasks import IMAGES, MEDIA, OFFICE


class Guidance:
    def __init__(self, available):
        self.available = available
        self.candidates = []
        self.excluded = []

    def offer(self, name, *, inspect=None, required=()):
        targets = self.available.get(name)
        if not targets:
            return
        try:
            if inspect:
                inspect()
        except ToolError as exc:
            self.excluded.append(
                {"tool": name, "code": exc.code, "reason": exc.message}
            )
            return
        item = {"tool": name}
        if name.endswith("_convert"):
            item["target_formats"] = targets
        if required:
            item["requires"] = list(required)
        self.candidates.append(item)


def image_info(source, ext, ctx, guidance):
    try:
        from PIL import Image, __version__
    except ImportError as exc:
        raise ToolError(
            "dependency_unavailable", "Install the image extra for image inspection."
        ) from exc
    try:
        with Image.open(source, formats=[IMAGES[ext]]) as image:
            width, height = image.size
            if width * height > ctx.max_pixels:
                raise ToolError(
                    "size_limit", "Image exceeds the configured pixel limit."
                )
            frames = getattr(image, "n_frames", 1)
            orientation = image.getexif().get(274, 1)
            facts = {
                "kind": "image",
                "format": image.format,
                "width_px": width,
                "height_px": height,
                "display_width_px": height if orientation in (5, 6, 7, 8) else width,
                "display_height_px": width if orientation in (5, 6, 7, 8) else height,
                "frames": frames,
                "color_mode": image.mode,
            }
            if frames == 1 and image.format in ("JPEG", "PNG"):
                image.load()
                has_alpha = "A" in image.getbands() or "transparency" in image.info
                transparent = (
                    has_alpha
                    and image.convert("RGBA").getchannel("A").getextrema()[0] < 255
                )
                facts["transparent_pixels"] = transparent
                guidance.offer("image_resize", required=["max_edge_px"])
                guidance.offer("image_remove_background")

                def check_conversion():
                    from .image_conversion import check_source, compatible_icc

                    check_source(image, source)
                    compatible_icc(image)

                guidance.offer(
                    "image_convert",
                    inspect=check_conversion,
                    required=["background"] if transparent else [],
                )
            return facts, "Pillow", __version__
    except Image.DecompressionBombError as exc:
        raise ToolError("size_limit", "Image exceeds the safe pixel limit.") from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise ToolError(
            "invalid_file", "Cannot read this file as the selected image format."
        ) from exc


def media_info(source, ext, ctx, guidance):
    from .audio_conversion import inspect_audio
    from .media import video_stream
    from .media_conversion import probe
    from .movie_timing import inspect_movie
    from .video_conversion import stream_facts

    if "ffprobe" not in ctx.engines:
        raise ToolError(
            "dependency_unavailable",
            "Configure ffprobe for audio and video inspection.",
        )
    data = probe(
        ctx,
        source,
        MEDIA[ext],
        "format=format_name,duration:format_tags=major_brand:"
        "stream=index,codec_name,codec_type,width,height,channels,sample_rate,"
        "time_base,start_pts,duration_ts:stream_disposition=attached_pic",
    )
    streams = data.get("streams", [])
    if not streams or len(streams) > 128:
        raise ToolError(
            "unsupported_format", "Expected a media file with 1 to 128 streams."
        )
    container = data.get("format", {})
    facts = {
        "kind": "audio",
        "format": container.get("format_name"),
        "streams": streams,
    }
    if brand := container.get("tags", {}).get("major_brand"):
        facts["major_brand"] = brand
    if duration := container.get("duration"):
        try:
            facts["duration_ms"] = round(Fraction(duration) * 1000)
        except (ValueError, ZeroDivisionError):
            pass
    if any(
        s.get("codec_type") == "video"
        and not s.get("disposition", {}).get("attached_pic")
        for s in streams
    ):
        facts["kind"] = "video"
    audio = [s for s in streams if s.get("codec_type") == "audio"]

    def check_subtitle_duration(track):
        if track.get("duration_ts") is not None and track.get("time_base"):
            duration = int(track["duration_ts"]) * Fraction(track["time_base"])
            if duration > 1800:
                raise ToolError(
                    "size_limit",
                    "Subtitle generation accepts up to 30 minutes of audio.",
                )

    if ext in ("mp4", "mov"):
        if ext == "mp4":

            def check_picture():
                return video_stream(streams, ctx.max_pixels)

            guidance.offer("video_frame", inspect=check_picture, required=["time_ms"])
            guidance.offer("video_detect_cuts", inspect=check_picture)
            track = next(
                (s for s in audio if s.get("codec_name") in ("aac", "mp3")), None
            )
            if track:

                def check_speech():
                    check_picture()
                    check_subtitle_duration(track)

                guidance.offer("media_generate_subtitles", inspect=check_speech)
        guidance.offer(
            "video_convert",
            inspect=lambda: stream_facts(ctx, source, inspect_movie(source, ext)),
        )
    if ext in ("flac", "wav"):
        guidance.offer("audio_convert", inspect=lambda: inspect_audio(ctx, source, ext))
    if ext in ("mp3", "wav") and audio:
        codec = audio[0].get("codec_name", "")
        if (ext == "mp3" and codec == "mp3") or (
            ext == "wav" and codec.startswith("pcm_")
        ):
            if audio[0].get("channels") in (1, 2):
                guidance.offer("audio_trim", required=["start_ms", "end_ms"])
            guidance.offer(
                "media_generate_subtitles",
                inspect=lambda: check_subtitle_duration(audio[0]),
            )
    return facts, "ffprobe", ctx.versions["ffprobe"]


def document_info(source, ext, ctx, guidance):
    try:
        from pypdf import PdfReader, __version__
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise ToolError(
            "dependency_unavailable", "Install the documents extra."
        ) from exc
    if ext in OFFICE:
        try:
            from .documents import check_package
        except ImportError as exc:
            raise ToolError(
                "dependency_unavailable", "Install the documents extra."
            ) from exc
        limit = min(256 * 1024 * 1024, ctx.max_output_bytes * 2)
        check_package(source, limit)
        facts = {"kind": "document", "format": ext.upper()}
        guidance.offer("document_to_pdf")

        def inspect_editable():
            _, counts = check_package(source, limit, editable=True)
            facts.update(counts)

        guidance.offer("document_convert", inspect=inspect_editable)
        return facts, "A-Toolbox", package_version("a-toolbox")
    try:
        with source.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ToolError("invalid_file", "The file has no PDF header.")
            stream.seek(0)
            pdf = PdfReader(stream)
            facts = {"kind": "document", "format": "PDF", "encrypted": pdf.is_encrypted}
            if not pdf.is_encrypted:
                from .cited_pdf import check_page_count

                count = len(pdf.pages)
                facts["pages"] = count
                guidance.offer(
                    "document_extract", inspect=lambda: check_page_count(count)
                )
    except (PdfReadError, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise ToolError("invalid_file", "Cannot read the PDF page tree.") from exc
    return facts, "pypdf", __version__


def run(operation, source, output, arguments, ctx):
    guidance = Guidance(arguments["available_tasks"])
    ext = source.suffix[1:].lower()
    reader = (
        image_info if ext in IMAGES else media_info if ext in MEDIA else document_info
    )
    facts, engine, version = reader(source, ext, ctx, guidance)
    report = {
        **facts,
        "bytes": source.stat().st_size,
        "candidate_tasks": guidance.candidates,
        "excluded_tasks": guidance.excluded,
    }
    content = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode(
        "utf-8"
    )
    if len(content) > ctx.max_output_bytes:
        raise ToolError("size_limit", "The inspection report exceeds the output limit.")
    output.write_bytes(content)
    if json.loads(output.read_bytes()) != report:
        raise ToolError(
            "invalid_output", "The inspection report could not be verified."
        )
    return Product(report, engine, version)
