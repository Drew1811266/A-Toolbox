"""Inspect playback controls and preserve simple QuickTime edit durations."""

import struct
from dataclasses import dataclass, field
from fractions import Fraction

from a_toolbox.contracts import ToolError

MP4_BRANDS = {
    b"isom",
    b"mp41",
    b"mp42",
    b"avc1",
    b"M4V ",
    *(f"iso{i}".encode() for i in range(2, 10)),
}
CONTAINERS = {
    b"file": {b"moov"},
    b"moov": {b"trak"},
    b"trak": {b"edts", b"mdia"},
    b"mdia": {b"minf"},
    b"minf": {b"stbl", b"dinf"},
    b"aac": {b"wave"},
}

# Unknown playback boxes can carry information ffprobe never reports. Keep
# descriptive metadata separate from the media structures this profile verifies.
LEAVES = {
    b"file": {b"ftyp", b"mdat", b"wide", b"pnot"},
    b"moov": {b"mvhd", b"iods"},
    b"trak": {b"tkhd", b"tapt"},
    b"edts": {b"elst"},
    b"mdia": {b"mdhd", b"hdlr"},
    b"minf": {b"vmhd", b"smhd", b"hdlr"},
    b"dinf": {b"dref"},
    b"stbl": {
        b"stsd",
        b"stts",
        b"ctts",
        b"stss",
        b"stsz",
        b"stz2",
        b"stsc",
        b"stco",
        b"co64",
        b"sgpd",
        b"sbgp",
    },
    b"avc": {b"avcC", b"pasp", b"colr", b"btrt", b"fiel"},
    b"aac": {b"esds", b"btrt", b"chan"},
    b"wave": {b"frma", b"mp4a", b"esds", bytes(4)},
}
DESCRIPTIVE = {b"udta", b"meta", b"free", b"skip"}


def invalid_movie():
    return ToolError(
        "invalid_file", "The movie has incomplete or inconsistent container headers."
    )


def unsupported_controls():
    return ToolError(
        "unsupported_format",
        "This movie uses playback controls outside the qualified stream-copy profile.",
    )


def boxes(stream, start, end):
    while start < end:
        if end - start < 8:
            raise invalid_movie()
        stream.seek(start)
        length, name = struct.unpack(">I4s", stream.read(8))
        if length == 1:
            if end - start < 16:
                raise invalid_movie()
            length = int.from_bytes(stream.read(8), "big")
        elif length == 0:
            length = end - start
        body = stream.tell()
        following = start + length
        if not body <= following <= end:
            raise invalid_movie()
        yield name, body, following
        start = following


def playback_boxes(stream, parent, start, end, track=-1):
    next_track = 0
    for name, body, following in boxes(stream, start, end):
        if name in CONTAINERS.get(parent, ()):
            if name == b"trak":
                if next_track > 1:
                    raise unsupported_controls()
                yield from playback_boxes(stream, name, body, following, next_track)
                next_track += 1
            else:
                yield from playback_boxes(stream, name, body, following, track)
        elif parent == b"stbl" and name == b"stsd":
            stream.seek(body)
            if following - body < 8 or stream.read(8) != b"\0\0\0\0\0\0\0\1":
                raise unsupported_controls()
            entries = boxes(stream, body + 8, following)
            sample = next(entries, None)
            if not sample or next(entries, None) is not None:
                raise invalid_movie()
            kind, begin, stop = sample
            if kind in (b"avc1", b"avc3"):
                # A VisualSampleEntry has 78 fixed bytes before its child atoms.
                if stop - begin < 78:
                    raise invalid_movie()
                yield track, b"stsd", kind, begin, stop
                yield from playback_boxes(stream, b"avc", begin + 78, stop, track)
            elif kind == b"mp4a":
                stream.seek(begin + 8)
                version = int.from_bytes(stream.read(2), "big")
                size = {0: 28, 1: 44, 2: 64}.get(version)
                if size is None or stop - begin < size:
                    raise unsupported_controls()
                yield from playback_boxes(stream, b"aac", begin + size, stop, track)
            else:
                raise ToolError(
                    "unsupported_format",
                    "Use one H.264 video stream and optional AAC audio.",
                )
        else:
            if name not in LEAVES[parent] and name not in DESCRIPTIVE:
                raise unsupported_controls()
            yield track, parent, name, body, following


@dataclass
class Movie:
    timescale: int = 0
    controls: dict = field(default_factory=dict)
    # A field key identifies a movie, track or edit duration. Its value includes
    # the destination byte offset and integer width, needed only in private staging.
    durations: dict = field(default_factory=dict)
    has_edits: bool = False
    colours: dict = field(default_factory=dict)
    channel_counts: dict = field(default_factory=dict)

    def duration(self, key, head, body, offset, width):
        if key in self.durations or offset + width > len(head):
            raise invalid_movie()
        value = int.from_bytes(head[offset : offset + width], "big")
        if value in (0, (1 << (width * 8)) - 1):
            raise unsupported_controls()
        self.durations[key] = (value, body + offset, width)


def inspect_movie(path, fmt):
    movie = Movie()
    brand = None
    sizes, coded, aspects, apertures = {}, {}, {}, {}
    with path.open("rb") as stream:
        for track, parent, kind, body, end in playback_boxes(
            stream, b"file", 0, path.stat().st_size
        ):
            stream.seek(body)
            head = stream.read(min(128, end - body))
            key = (track, kind)
            if parent == b"file" and kind == b"ftyp":
                if brand is not None or len(head) < 8:
                    raise invalid_movie()
                brand = head[:4]
            elif (parent, kind) in (
                (b"moov", b"mvhd"),
                (b"mdia", b"mdhd"),
                (b"trak", b"tkhd"),
            ):
                if not head or head[0] not in (0, 1) or key in movie.controls:
                    raise invalid_movie()
                width = 8 if head[0] else 4
                offset = 4 + 2 * width  # after creation and modification timestamps
                if kind == b"tkhd":
                    if len(head) != (96 if width == 8 else 84):
                        raise invalid_movie()
                    movie.duration(key, head, body, offset + 8, width)
                    # Track flags, layer, group, volume and display matrix.
                    movie.controls[key] = (head[1:4], head[-52:-8])
                    sizes[track] = struct.unpack(">II", head[-8:])
                else:
                    if len(head) < offset + 4 + width:
                        raise invalid_movie()
                    scale = int.from_bytes(head[offset : offset + 4], "big")
                    if not scale:
                        raise invalid_movie()
                    if kind == b"mvhd":
                        movie.timescale = scale
                        movie.duration(key, head, body, offset + 4, width)
                        control = offset + 4 + width
                        movie.controls[key] = (
                            scale,
                            head[control : control + 6],
                            head[control + 16 : control + 52],
                        )
                    else:
                        movie.controls[key] = scale
            elif parent == b"edts" and kind == b"elst":
                if len(head) < 8 or head[0] not in (0, 1) or key in movie.controls:
                    raise invalid_movie()
                width = 8 if head[0] else 4
                count = int.from_bytes(head[4:8], "big")
                if count not in (1, 2):
                    raise unsupported_controls()
                if end - body != 8 + count * (width * 2 + 4):
                    raise invalid_movie()
                starts = []
                for i in range(count):
                    offset = 8 + i * (width * 2 + 4)
                    start = int.from_bytes(
                        head[offset + width : offset + width * 2], "big", signed=True
                    )
                    speed = head[offset + width * 2 : offset + width * 2 + 4]
                    if speed != b"\0\1\0\0" or (
                        start != -1 if i < count - 1 else start < 0
                    ):
                        raise unsupported_controls()
                    starts.append(start)
                    movie.duration((*key, i), head, body, offset, width)
                movie.has_edits = True
                movie.controls[key] = starts
            elif parent == b"dinf" and kind == b"dref":
                # Standard self-contained URL/alias entries carry flag 1. External
                # media references cannot participate in a one-file conversion.
                if (
                    len(head) < 20
                    or head[4:8] != b"\0\0\0\1"
                    or head[12:16] not in (b"url ", b"alis")
                    or head[16:20] != b"\0\0\0\1"
                ):
                    raise unsupported_controls()
            elif (parent, kind) == (b"minf", b"smhd"):
                if head != bytes(8):  # full-box flags, signed 8.8 balance, reserved
                    raise unsupported_controls()
            elif (parent, kind) == (b"minf", b"vmhd"):
                if head != b"\0\0\0\1" + bytes(8):  # default graphics mode and opcolor
                    raise unsupported_controls()
            elif (parent, kind) == (b"aac", b"chan"):
                # Core Audio assigns distinct meanings to two channels, such as
                # normal L/R, matrix stereo and mid/side. ffprobe labels all
                # three stereo. Only ordinary mono and L/R match this profile.
                if len(head) != 16 or track in movie.channel_counts:
                    raise unsupported_controls()
                flags, tag, bitmap, descriptions = struct.unpack(">4I", head)
                if (
                    flags
                    or bitmap
                    or descriptions
                    or tag not in ((100 << 16) | 1, (101 << 16) | 2)
                ):
                    raise ToolError(
                        "unsupported_format",
                        "This movie has an unqualified QuickTime audio channel assignment.",
                    )
                movie.channel_counts[track] = tag & 65535
            elif parent == b"stbl" and kind in (b"sgpd", b"sbgp"):
                # Only the AAC pre-roll groups in the qualified profile. Compare
                # their actual roll distance and sample assignments across files.
                if (
                    head[4:8] not in (b"roll", b"prol")
                    or end - body > len(head)
                    or (*key, head[4:8]) in movie.controls
                ):
                    raise unsupported_controls()
                movie.controls[*key, head[4:8]] = head
            elif parent == b"stsd" and kind in (b"avc1", b"avc3"):
                coded[track] = struct.unpack_from(">HH", head, 24)
            elif parent == b"avc" and kind == b"pasp":
                if len(head) != 8 or track in aspects:
                    raise invalid_movie()
                horizontal, vertical = struct.unpack(">II", head)
                if not vertical or not horizontal:
                    raise invalid_movie()
                aspects[track] = Fraction(horizontal, vertical)
            elif parent == b"trak" and kind == b"tapt":
                if track in apertures:
                    raise invalid_movie()
                aperture = {}
                for name, start, stop in boxes(stream, body, end):
                    if (
                        name not in (b"clef", b"prof", b"enof")
                        or name in aperture
                        or stop - start != 12
                    ):
                        raise unsupported_controls()
                    stream.seek(start)
                    flags, w, h = struct.unpack(">III", stream.read(12))
                    if flags:
                        raise unsupported_controls()
                    aperture[name] = (w, h)
                apertures[track] = aperture
            elif (parent, kind) == (b"avc", b"colr"):
                subtype = head[:4]
                if track in movie.colours or (subtype, len(head)) not in (
                    (b"nclc", 10),
                    (b"nclx", 11),
                ):
                    raise unsupported_controls()
                flags = head[10] if subtype == b"nclx" else 0
                primary, transfer, matrix = struct.unpack_from(">3H", head, 4)
                if (
                    flags & 127
                    or primary == 9
                    or transfer in (16, 18)
                    or matrix in (9, 10)
                ):
                    raise unsupported_controls()
                movie.colours[track] = (primary, transfer, matrix, flags)
            elif (parent, kind) == (b"avc", b"fiel"):
                movie.controls[key] = head
    if (fmt == "mov" and brand != b"qt  ") or (
        fmt == "mp4" and brand not in MP4_BRANDS
    ):
        raise ToolError(
            "invalid_file", "The movie's file-type brand does not match its filename."
        )
    if not 0 < movie.timescale <= 2**31 - 1 or (0, b"tkhd") not in movie.controls:
        raise invalid_movie()
    for track, (width, height) in coded.items():
        # MP4 may put the aspect-adjusted width directly in the track header.
        # MOV can express the same display in a full-frame aperture instead.
        encoded_size = (width << 16, height << 16)
        aspect = aspects.get(track, Fraction(1))
        displayed = (int(encoded_size[0] * aspect), encoded_size[1])
        if sizes.get(track) not in (encoded_size, displayed):
            raise unsupported_controls()
        if track in apertures:
            full_frame = (int(width * aspect + Fraction(1, 2)) << 16, encoded_size[1])
            if apertures[track] != {
                b"clef": full_frame,
                b"prof": full_frame,
                b"enof": encoded_size,
            }:
                raise unsupported_controls()
        movie.controls[track, b"geometry"] = (encoded_size, aspect)
    return movie


def preserve_timing(original, output, fmt):
    encoded = inspect_movie(output, fmt)
    if (
        encoded.controls != original.controls
        or encoded.durations.keys() != original.durations.keys()
        or any(
            encoded.colours.get(index) != colour
            for index, colour in original.colours.items()
        )
    ):
        raise unsupported_controls()
    # MOV muxers may round the last edit up to an entire AAC packet. Both
    # movies now have the same timescales, track controls, edit count, media
    # starts and unit rates. Restore only their existing integer duration fields.
    with output.open("r+b") as stream:
        for key, (current, position, width) in encoded.durations.items():
            wanted = original.durations[key][0]
            if wanted != current:
                if wanted.bit_length() > width * 8:
                    raise unsupported_controls()
                stream.seek(position)
                stream.write(wanted.to_bytes(width, "big"))
    verified = inspect_movie(output, fmt)
    if verified.controls != original.controls or any(
        verified.durations[key][0] != value[0]
        for key, value in original.durations.items()
    ):
        raise ToolError(
            "invalid_output", "The movie's playback timing could not be verified."
        )
    return verified
