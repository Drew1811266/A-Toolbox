"""Directed built-in conversions and the fixed-output interface used by v1 plug-ins."""

import re
from dataclasses import dataclass, field
from typing import ClassVar

from .contracts import RESULT_SCHEMA, URL_RESULT_SCHEMA
from .video_urls import MAX_URL_LENGTH

EXTENSION = re.compile(r"[a-z0-9]{1,12}\Z")
WRITER_FILTERS = {"docx": "Office Open XML Text", "odt": "writer8"}


@dataclass(frozen=True)
class Route:
    source: str
    target: str
    extensions: tuple[str, ...]
    suffix: str
    mime_type: str
    profile: str
    constraints: str
    losses: str
    needs: tuple[str, ...] = ()
    options: tuple[str, ...] = ()


@dataclass
class Task:
    # These class attributes keep the external major-1 constructor path-only.
    source_key = "path"
    source_schema: ClassVar[dict] = {
        "type": "string",
        "minLength": 1,
        "description": "File path relative to this workspace.",
    }
    output_schema = RESULT_SCHEMA

    name: str
    title: str
    description: str
    input_label: str
    output_label: str
    formats: dict = field(default_factory=dict)
    parameters: dict = field(default_factory=dict)
    required: list[str] = field(default_factory=list)
    routes: tuple[Route, ...] = ()

    def __post_init__(self):
        if not self.routes:
            return
        if self.formats or {"path", "target_format"} & self.parameters.keys():
            raise ValueError(
                "A directed task must use its declared routes and target_format."
            )
        aliases = {}
        pairs = set()
        for route in self.routes:
            if (
                not route.extensions
                or not all(
                    EXTENSION.fullmatch(s)
                    for s in (
                        route.source,
                        route.target,
                        route.suffix,
                        *route.extensions,
                    )
                )
                or "/" not in route.mime_type
                or not route.profile
                or route.source == route.target
                or set(route.options) - self.parameters.keys()
            ):
                raise ValueError(f"Invalid route for {self.name}.")
            pair = (route.source, route.target)
            if pair in pairs:
                raise ValueError(f"Conflicting route for {self.name}: {pair}.")
            pairs.add(pair)
            for ext in route.extensions:
                if aliases.setdefault(ext, route.source) != route.source:
                    raise ValueError(f"Ambiguous source suffix for {self.name}: {ext}.")

    def directions(self):
        if self.routes:
            return self.routes
        # External major 1 permits one fixed output per suffix, including same-format tasks.
        return tuple(
            Route(ext, suffix, (ext,), suffix, mime, "", "", "")
            for ext, (suffix, mime) in self.formats.items()
        )

    @property
    def input_schema(self):
        properties = {self.source_key: self.source_schema.copy()}
        required = [self.source_key]
        if self.routes:
            properties["target_format"] = {
                "type": "string",
                "minLength": 1,
                "maxLength": 12,
                "pattern": "^[a-z0-9]+$",
                "description": "Destination format for this file.",
            }
            required.append("target_format")
        return {
            "type": "object",
            "properties": {**properties, **self.parameters},
            "required": [*required, *self.required],
            "additionalProperties": False,
        }


class VideoDownloadTask(Task):
    source_key = "url"
    source_schema: ClassVar[dict] = {
        "type": "string",
        "minLength": 1,
        "maxLength": MAX_URL_LENGTH,
        "description": "HTTPS link to one public video on a listed platform.",
    }
    output_schema = URL_RESULT_SCHEMA


def image_metadata_summary(source: str, *, include_icc: bool) -> str:
    text_fields = "JPEG comments" if source == "jpeg" else "PNG text chunks"
    summary = f"The conversion removes EXIF (including GPS), XMP and {text_fields}."
    if include_icc:
        summary += (
            " It copies any compatible ICC profile in full, "
            "including its description and copyright."
        )
    return summary


def conversion_task(name: str) -> Task:
    """Create each built-in declaration when its worker is registered."""
    if name == "image_convert":
        return Task(
            name,
            "Convert an image",
            "Convert a still image between JPEG and PNG.",
            "Still JPEG or PNG",
            "JPEG or PNG",
            parameters={
                "background": {
                    "type": "string",
                    "pattern": "^#[0-9a-fA-F]{6}$",
                    "minLength": 7,
                    "maxLength": 7,
                    "description": "Matte color for transparent pixels in JPEG, written as #RRGGBB.",
                }
            },
            routes=(
                Route(
                    "jpeg",
                    "png",
                    ("jpg", "jpeg"),
                    "png",
                    "image/png",
                    "png-8bit",
                    "One 8-bit grayscale or RGB still image. Color must be untagged or sRGB.",
                    "Decoded pixels are preserved. "
                    + image_metadata_summary("jpeg", include_icc=True),
                    ("pillow.read.jpeg", "pillow.write.png", "pillow.read.png"),
                ),
                Route(
                    "png",
                    "jpeg",
                    ("png",),
                    "jpg",
                    "image/jpeg",
                    "jpeg-q90-444",
                    "One 8-bit grayscale, RGB or RGBA still image with untagged or sRGB color. Transparent pixels require a background color.",
                    "JPEG uses quality 90 and 4:4:4 chroma sampling. "
                    + image_metadata_summary("png", include_icc=True),
                    ("pillow.read.png", "pillow.write.jpeg", "pillow.read.jpeg"),
                    ("background",),
                ),
            ),
        )
    if name == "audio_convert":
        # Both recordings are reopened with ffprobe and decoded to signed PCM for verification.
        shared = (
            "ffmpeg.demuxer.wav",
            "ffmpeg.demuxer.flac",
            "ffprobe.demuxer.wav",
            "ffprobe.demuxer.flac",
            "ffmpeg.decoder.pcm_s16le",
            "ffmpeg.decoder.flac",
            "ffmpeg.encoder.pcm_s16le",
            "ffmpeg.muxer.s16le",
        )
        constraints = "One mono or stereo 16-bit audio stream."
        losses = "Samples, sample rate and channel order are preserved. Container metadata may change."
        return Task(
            name,
            "Convert audio",
            "Convert between WAV and FLAC while preserving the audio samples.",
            "16-bit PCM WAV or FLAC",
            "16-bit PCM WAV or FLAC",
            routes=(
                Route(
                    "wav",
                    "flac",
                    ("wav",),
                    "flac",
                    "audio/flac",
                    "flac-s16",
                    constraints,
                    losses,
                    (*shared, "ffmpeg.muxer.flac", "ffmpeg.encoder.flac"),
                ),
                Route(
                    "flac",
                    "wav",
                    ("flac",),
                    "wav",
                    "audio/wav",
                    "wav-pcm-s16le",
                    constraints,
                    losses,
                    (*shared, "ffmpeg.muxer.wav"),
                ),
            ),
        )
    if name == "video_convert":
        return Task(
            name,
            "Convert a video container",
            "Copy H.264 video and optional AAC audio between MP4 and MOV.",
            "H.264 MP4 or MOV",
            "H.264 MP4 or MOV",
            routes=tuple(
                Route(
                    source,
                    target,
                    (source,),
                    target,
                    mime,
                    "h264-aac-copy",
                    "One SDR H.264 video stream and optional AAC audio. Use a self-contained, nonfragmented movie without extra tracks or chapters.",
                    "Encoded packets are copied. Container-specific metadata may change.",
                    (
                        "ffmpeg.demuxer.mov",
                        "ffprobe.demuxer.mov",
                        f"ffmpeg.muxer.{target}",
                    ),
                )
                for source, target, mime in (
                    ("mp4", "mov", "video/quicktime"),
                    ("mov", "mp4", "video/mp4"),
                )
            ),
        )
    if name == "document_convert":
        return Task(
            name,
            "Convert an editable document",
            "Convert a self-contained Writer document between DOCX and ODT.",
            "DOCX or ODT",
            "DOCX or ODT",
            routes=tuple(
                Route(
                    source,
                    target,
                    (source,),
                    target,
                    mime,
                    f"writer-{target}",
                    "Self-contained paragraphs, simple tables, embedded PNG or JPEG pictures and paragraph page breaks. Accept or reject tracked changes and convert fields to text first.",
                    "Fonts and Writer import or export can change layout and pagination.",
                    (
                        f"writer.import.{WRITER_FILTERS[source]}",
                        f"writer.export.{WRITER_FILTERS[target]}",
                    ),
                )
                for source, target, mime in (
                    ("docx", "odt", "application/vnd.oasis.opendocument.text"),
                    (
                        "odt",
                        "docx",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    ),
                )
            ),
        )
    raise ValueError(f"Unknown built-in conversion task: {name}.")
