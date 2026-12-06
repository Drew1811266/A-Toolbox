"""Verify stream-copy rewraps against source packets, playback controls and timing."""

import hashlib
import xml.etree.ElementTree as ET
from fractions import Fraction

from a_toolbox.contracts import Product, ToolError

from .media_conversion import engine_output, file_input, probe, write_media
from .movie_timing import inspect_movie, preserve_timing, unsupported_controls

STREAM_FIELDS = (
    "codec_type,codec_name,codec_tag_string,profile,level,extradata_hash,width,height,"
    "pix_fmt,field_order,sample_aspect_ratio,color_range,color_space,color_transfer,"
    "color_primaries,chroma_location,sample_rate,channels,channel_layout,initial_padding"
)


def stream_facts(context, path, movie):
    data = probe(
        context,
        path,
        "mov",
        "stream=index,time_base,start_pts,duration_ts,nb_frames,"
        + STREAM_FIELDS
        + ":stream_disposition:stream_side_data:stream_tags=language:chapter=id:format=nb_stream_groups",
        hash_data=True,
    )
    streams = data.get("streams", [])
    kinds = sorted((s.get("codec_type"), s.get("codec_name")) for s in streams)
    if (
        kinds not in ([("video", "h264")], [("audio", "aac"), ("video", "h264")])
        or data.get("chapters")
        or data.get("format", {}).get("nb_stream_groups", 0)
    ):
        raise ToolError(
            "unsupported_format",
            "Use one H.264 video stream, optional AAC audio and no chapters or extra tracks.",
        )
    tracks = {}
    for info in streams:
        kind = info["codec_type"]
        expected_channels = movie.channel_counts.get(info["index"])
        if expected_channels is not None and info.get("channels") != expected_channels:
            raise unsupported_controls()
        if (
            not info.get("extradata_hash")
            or info.get("disposition", {}).get("attached_pic")
            or info.get("color_transfer") in ("smpte2084", "arib-std-b67")
            or info.get("color_primaries") == "bt2020"
            or info.get("color_space") in ("bt2020nc", "bt2020c")
        ):
            raise unsupported_controls()
        rotation = 0
        for side in info.get("side_data_list", []):
            if side.get("side_data_type") != "Display Matrix" or kind != "video":
                raise unsupported_controls()
            rotation = side.get("rotation")
            if rotation not in (-180, -90, 0, 90, 180):
                raise unsupported_controls()
            try:
                matrix = [
                    int(value)
                    for row in side["displaymatrix"].splitlines()
                    if row.strip()
                    for value in row.split(":", 1)[1].split()
                ]
            except (KeyError, IndexError, ValueError) as exc:
                raise unsupported_controls() from exc
            if (
                len(matrix) != 9
                or matrix[2]
                or matrix[5]
                or matrix[8] != 1 << 30
                or (matrix[0], matrix[1], matrix[3], matrix[4])
                not in (
                    (65536, 0, 0, 65536),
                    (0, -65536, 65536, 0),
                    (-65536, 0, 0, -65536),
                    (0, 65536, -65536, 0),
                )
            ):
                raise unsupported_controls()
        if kind == "video":
            if min(info.get("width", 0), info.get("height", 0)) <= 0:
                raise ToolError(
                    "invalid_file", "The movie has no readable video dimensions."
                )
            if info["width"] * info["height"] > context.max_pixels:
                raise ToolError(
                    "size_limit", "Video exceeds the configured pixel limit."
                )
        try:
            scale = Fraction(info["time_base"])
            start, duration = (
                int(info[k]) * scale for k in ("start_pts", "duration_ts")
            )
            if scale <= 0 or duration <= 0:
                raise ValueError
        except (KeyError, ValueError, ZeroDivisionError) as exc:
            raise unsupported_controls() from exc
        facts = {k: info.get(k) for k in STREAM_FIELDS.split(",")}
        facts.update(
            language=info.get("tags", {}).get("language", "und"),
            rotation=rotation,
            disposition=info.get("disposition", {}),
            start=start,
            duration=duration,
        )
        tracks[info["index"]] = (facts, scale, int(info.get("nb_frames", 0)))
    return tracks


def packet_signatures(context, path, tracks):
    # ffprobe hashes payloads in native code. Consume one XML packet record at a
    # time and retain one digest per track. Interleaving can change between muxers.
    command = [
        context.engines["ffprobe"],
        "-v",
        "error",
        *file_input("mov"),
        "-show_packets",
        "-show_data_hash",
        "sha256",
        "-show_entries",
        "packet=stream_index,pts,dts,duration,size,flags,data_hash:packet_side_data=side_data_type,skip_samples,discard_padding,skip_reason,discard_reason",
        "-of",
        "xml",
        path,
    ]
    hashes = {index: hashlib.sha256() for index in tracks}
    counts = dict.fromkeys(tracks, 0)
    total = 0
    container = None
    try:
        with engine_output(command) as stream:
            for event, item in ET.iterparse(stream, events=("start", "end")):
                if event == "start" and item.tag == "packets":
                    container = item
                elif event == "end" and item.tag == "packet":
                    packet = item.attrib
                    index = int(packet["stream_index"])
                    scale = tracks[index][1]
                    times = [
                        str(int(packet[k]) * scale) for k in ("pts", "dts", "duration")
                    ]
                    size = int(packet["size"])
                    if (
                        size <= 0
                        or not packet["data_hash"].startswith("SHA256:")
                        or "C" in packet["flags"]
                    ):
                        raise ValueError
                    digest = bytes.fromhex(packet["data_hash"][7:])
                    if len(digest) != 32:
                        raise ValueError
                    hashes[index].update(
                        ("|".join([*times, packet["flags"], str(size)]) + "\n").encode(
                            "ascii"
                        )
                    )
                    hashes[index].update(digest)
                    for side in item.findall("./side_data_list/side_data"):
                        if (
                            side.get("type") or side.get("side_data_type")
                        ) != "Skip Samples":
                            raise unsupported_controls()
                        # Includes AAC skip samples and discard padding when present.
                        hashes[index].update(ET.tostring(side).strip())
                    counts[index] += 1
                    total += size
                    if total > context.max_output_bytes:
                        raise ToolError(
                            "size_limit",
                            "The copied packets exceed the output size limit.",
                        )
                    container.remove(item)
    except (ET.ParseError, TypeError, ValueError, KeyError) as exc:
        raise ToolError(
            "invalid_file", "The movie contains unreadable or untimed packets."
        ) from exc
    for index, count in counts.items():
        declared = tracks[index][2]
        if not count or (declared and declared != count):
            raise ToolError(
                "invalid_file",
                "The movie's packet counts do not match its track headers.",
            )
    return {
        index: (counts[index], digest.hexdigest()) for index, digest in hashes.items()
    }


def convert(source, output, arguments, context):
    fmt, target = source.suffix[1:].lower(), arguments["target_format"]
    movie = inspect_movie(source, fmt)
    tracks = stream_facts(context, source, movie)
    before = packet_signatures(context, source, tracks)
    video, scale, _ = next(
        track for track in tracks.values() if track[0]["codec_type"] == "video"
    )
    if scale.numerator != 1 or scale.denominator > 2**31 - 1:
        raise unsupported_controls()
    write_media(
        context,
        source,
        "mov",
        output,
        target,
        [
            "-map",
            "0",
            "-c",
            "copy",
            "-copyts",
            "-copytb",
            "1",
            "-avoid_negative_ts",
            "disabled",
            "-movie_timescale",
            str(movie.timescale),
            "-video_track_timescale",
            str(scale.denominator),
            "-use_editlist",
            "1" if movie.has_edits else "0",
        ],
    )
    try:
        encoded = preserve_timing(movie, output, target)
        reopened = stream_facts(context, output, encoded)
        after = packet_signatures(context, output, reopened)
    except ToolError as exc:
        if exc.code == "invalid_file":
            raise ToolError(
                "invalid_output",
                "The exported movie could not be independently verified.",
            ) from exc
        raise
    if {k: v[0] for k, v in tracks.items()} != {k: v[0] for k, v in reopened.items()}:
        raise ToolError(
            "unsupported_format",
            "The target container cannot preserve this movie's playback properties or stream language.",
        )
    if before != after:
        raise ToolError(
            "invalid_output",
            "The remux did not preserve every encoded packet and its timing.",
        )
    props = {
        "source_format": fmt,
        "target_format": target,
        "profile": "h264-aac-copy",
        "stream_copy": True,
        "width_px": video["width"],
        "height_px": video["height"],
        "rotation_degrees": video["rotation"],
        "duration_ms": movie.durations[(-1, b"mvhd")][0] * 1000 / movie.timescale,
        "audio_codec": None,
    }
    for index, (facts, _, _) in tracks.items():
        kind = facts["codec_type"]
        props[kind + "_codec"] = facts["codec_name"]
        props[kind + "_language"] = facts["language"]
        props[kind + "_packets"] = before[index][0]
    return Product(props, "FFmpeg", context.versions["ffmpeg"])
