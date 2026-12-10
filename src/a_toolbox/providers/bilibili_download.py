"""Assemble an eligible single-part Bilibili upload from its original tracks."""

from pathlib import Path
from tempfile import TemporaryDirectory

from yt_dlp.extractor.bilibili import BiliBiliIE

from a_toolbox.contracts import ToolError

from .media_conversion import engine_output, file_input, probe
from .video_download import (
    AAC,
    _incompatible,
    _invalid_media,
    _media_url,
    _network_failure,
    _number,
    _restricted,
    _size_limit,
    _unavailable,
)

API = "https://api.bilibili.com/x/"


def _data(reply):
    code = reply.get("code")
    if code in (-404, 62002):
        raise _unavailable()
    if code in (-101, -104, -403, 62004, 87007):
        raise _restricted()
    if code != 0 or not isinstance(reply.get("data"), dict):
        raise _network_failure()
    return reply["data"]


def public_duration(post, reply):
    view = _data(reply)
    if view.get("bvid") != post.id:
        raise _unavailable()
    rights = view.get("rights") or {}
    if (
        view.get("state") != 0
        or rights.get("download") != 1
        or any(rights.get(k) for k in ("pay", "ugc_pay", "arc_pay", "ugc_pay_preview"))
        or any(
            view.get(k)
            for k in ("is_upower_exclusive", "is_upower_play", "is_chargeable_season")
        )
    ):
        raise _restricted()
    pages = view.get("pages")
    if (
        view.get("videos") != 1
        or not isinstance(pages, list)
        or len(pages) != 1
        or not isinstance(pages[0], dict)
        or pages[0].get("page") != 1
        or pages[0].get("from") != "vupload"
        or pages[0].get("weblink")
        or not _number(view.get("cid"))
        or view["cid"] != pages[0].get("cid")
        or view.get("redirect_url")
        or rights.get("is_stein_gate")
    ):
        raise ToolError(
            "unsupported_format", "Choose a single-part, finished Bilibili upload."
        )
    duration = _number(view.get("duration"))
    part_duration = _number(pages[0].get("duration"))
    if not duration or not part_duration or abs(part_duration - duration) > 1:
        raise _invalid_media()
    return duration


def _metadata(post, session):
    extractor = BiliBiliIE(session)
    # Query the requested BV and its one CID directly. This public player
    # route does not request a trial, an account, a playlist or recommendations.
    view = extractor._download_json(
        API + "web-interface/view", post.id, query={"bvid": post.id}
    )
    expected = public_duration(post, view)
    player = _data(
        extractor._download_json(
            API + "player/playurl",
            post.id,
            headers={"Referer": post.url},
            query={
                "bvid": post.id,
                "cid": view["data"]["cid"],
                "qn": 80,
                "fnval": 16,
                "fnver": 0,
            },
        )
    )
    duration = _number(player.get("timelength")) / 1000
    if (
        player.get("is_preview")
        or player.get("is_drm")
        or player.get("view_info")
        or not duration
        or abs(duration - expected) > 1
    ):
        raise _restricted()
    dash = player.get("dash") or {}
    if (
        not dash.get("video")
        or player.get("cur_production_type") not in (None, 0)
        or player.get("cur_language")
        or player.get("dubbing_info")
    ):
        raise _incompatible()
    has_audio = any(
        (
            dash.get("audio"),
            (dash.get("dolby") or {}).get("audio"),
            (dash.get("flac") or {}).get("audio"),
        )
    )
    if not has_audio and dash.get("audio") != []:
        raise _incompatible()
    # The pinned extractor flattens the audio representations and drops
    # language and role tags. Decline newly negotiated alternate tracks.
    if any(
        track.get("language") or track.get("audio_role") or track.get("is_dubbed")
        for track in dash.get("audio") or ()
    ):
        raise _incompatible()
    if any(
        f.get("drm") or f.get("drm_type") or f.get("widevine_pssh")
        for f in (*dash["video"], *(dash.get("audio") or []))
    ):
        raise _incompatible()
    return {
        "id": post.id,
        "duration": duration,
        "has_audio": has_audio,
        "formats": extractor.extract_formats(player),
    }


def _estimate(fmt, duration):
    return _number(fmt.get("filesize")) or _number(fmt.get("tbr")) * 125 * duration


def _select(info, max_pixels, staging, transfer):
    formats = [
        f
        for f in info["formats"]
        if isinstance(f, dict)
        and _media_url(f.get("url"), site="bilibili")
        and not any(
            f.get(k) for k in ("fragments", "manifest_url", "has_drm", "language")
        )
        and f.get("protocol") in (None, "https")
    ]
    pictures = [
        f
        for f in formats
        if f.get("ext") == "mp4"
        and f.get("acodec") in ("none", None)
        and str(f.get("vcodec")).split(".")[0] in ("h264", "avc1", "avc3")
        and f.get("dynamic_range") in (None, "SDR")
    ]
    sounds = [
        f
        for f in formats
        if f.get("ext") in ("m4a", "mp4")
        and f.get("vcodec") == "none"
        and AAC.fullmatch(str(f.get("acodec")))
    ]
    if not pictures or (info.get("has_audio", True) and not sounds):
        raise _incompatible()
    duration = info["duration"]
    sound_sizes = (
        [(fmt, _estimate(fmt, duration)) for fmt in sounds]
        if info.get("has_audio", True)
        else [(None, 0)]
    )
    smallest_sound = min(size for _, size in sound_sizes)
    # Inputs and output coexist during the stream copy. Size every track
    # once, even if the player lists many equivalent representations.
    budget = min(transfer, staging / 2.05)
    pictures_that_fit = []
    for picture in pictures:
        pixels = _number(picture.get("width")) * _number(picture.get("height"))
        size = _estimate(picture, duration)
        if 0 < pixels <= max_pixels and size + smallest_sound <= budget:
            quality = (pixels, _number(picture.get("tbr")), -size)
            pictures_that_fit.append((quality, picture, size))
    if not pictures_that_fit:
        raise _size_limit()
    _, picture, picture_size = max(pictures_that_fit, key=lambda item: item[0])
    fitting_sounds = [f for f, size in sound_sizes if picture_size + size <= budget]
    sound = max(fitting_sounds, key=lambda f: _number((f or {}).get("tbr")))
    return picture, sound


def _track(context, path, kind, codec):
    data = probe(
        context,
        path,
        "mov",
        "stream=codec_type,codec_name,start_time,nb_read_packets",
        count_packets=True,
        max_pixels=context.max_pixels,
    )
    streams = data.get("streams", [])
    if len(streams) != 1 or (
        streams[0].get("codec_type"),
        streams[0].get("codec_name"),
    ) != (kind, codec):
        raise _incompatible()
    if not _number(streams[0].get("nb_read_packets")):
        raise _invalid_media()
    return streams[0]


def download(post, session, transport, output, context, copy_media):
    info = _metadata(post, session)
    picture, sound = _select(
        info, context.max_pixels, context.max_output_bytes, transport.remaining_bytes
    )
    with TemporaryDirectory(dir=output.parent, prefix=".bili-") as folder:
        command = [
            context.engines["ffmpeg"],
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-n",
            "-copyts",
        ]
        budget = context.max_output_bytes
        tracks = []
        for fmt, kind, codec in ((picture, "video", "h264"), (sound, "audio", "aac")):
            if fmt is None:
                continue
            path = Path(folder) / (kind + ".mp4")
            with path.open("xb") as dest:
                copy_media(
                    transport,
                    fmt,
                    dest,
                    min(budget, transport.remaining_bytes),
                    referer=post.url,
                )
            budget -= path.stat().st_size
            if budget <= 0:
                raise _size_limit()
            tracks.append(_track(context, path, kind, codec))
            command.extend([*file_input("mov"), "-i", path])
        command.extend(["-map", "0:v:0"])
        if sound:
            command.extend(["-map", "1:a:0"])
        command.extend(
            [
                "-c",
                "copy",
                "-avoid_negative_ts",
                "disabled",
                "-use_editlist",
                "1",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-fs",
                str(budget),
                "-f",
                "mp4",
                output,
            ]
        )
        with engine_output(command) as process:
            process.read(1)
        if output.stat().st_size >= budget:
            raise _size_limit()
        joined = probe(
            context,
            output,
            "mov",
            "stream=codec_type,start_time,nb_read_packets",
            count_packets=True,
        ).get("streams", [])
        if len(joined) != len(tracks) or any(
            a.get("codec_type") != b.get("codec_type")
            or a.get("nb_read_packets") != b.get("nb_read_packets")
            or abs(float(a["start_time"]) - float(b["start_time"])) > 0.002
            for a, b in zip(tracks, joined, strict=True)
        ):
            raise _invalid_media()
    return info, {**picture, "acodec": sound["acodec"] if sound else "none"}
