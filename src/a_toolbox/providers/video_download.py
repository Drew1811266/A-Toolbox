"""Fetch and verify one public video in the worker's private staging area."""

import gzip
import hashlib
import io
import logging
import math
import os
import re
import ssl
import time
import zlib
from collections import Counter
from copy import copy
from functools import partial
from http.client import HTTPException
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

import yt_dlp_ejs
from yt_dlp import YoutubeDL
from yt_dlp.cookies import YoutubeDLCookieJar
from yt_dlp.extractor.youtube import YoutubeIE
from yt_dlp.extractor.youtube.jsc._builtin import vendor
from yt_dlp.extractor.youtube.jsc._builtin.deno import DenoJCP
from yt_dlp.extractor.youtube.jsc._builtin.ejs import ScriptSource
from yt_dlp.globals import plugin_dirs
from yt_dlp.networking import Request, Response
from yt_dlp.networking.exceptions import HTTPError as ExtractorHTTPError
from yt_dlp.networking.exceptions import TransportError
from yt_dlp.utils import GeoRestrictedError, YoutubeDLError, parse_codecs
from yt_dlp.utils.networking import HTTPHeaderDict, std_headers
from yt_dlp.version import __version__
from yt_dlp_ejs.yt import solver

from a_toolbox.contracts import Product, ToolError
from a_toolbox.video_urls import URL_HINT, video_post

from .download_http import METADATA_BYTES, DownloadHTTP, allowed_host
from .media_conversion import engine_output, file_input, probe
from .movie_timing import MP4_BRANDS, boxes

RANGE_BYTES = 8 << 20  # YouTube's direct HTTP formats use ranges below 10 MiB.
AAC = re.compile(r"aac|mp4a\.(?:40\.(?:1|2|3|4|5|6|17|19|20|23|29|39|42)|66|67|68)")


def check_runtime():
    """Verify the two installed EJS assets without contacting the site or running JS."""
    if yt_dlp_ejs.version != vendor.VERSION:
        raise ImportError("Install the matched yt-dlp and EJS versions.")
    for name, load in (("core", solver.core), ("lib", solver.lib)):
        digest = hashlib.sha3_512(load().encode()).hexdigest()
        if digest != vendor.HASHES[f"yt.solver.{name}.min.js"]:
            raise ImportError("Restore the packaged YouTube challenge solver.")


class PackagedDenoJCP(DenoJCP):
    # These hooks belong to the pinned yt-dlp/EJS pair. Even if an installed
    # asset disappears mid-job, no other solver source is eligible.
    _DENO_BASE_OPTIONS = (*DenoJCP._DENO_BASE_OPTIONS, "--deny-net", "--deny-import")

    def __init__(self, original, scratch):
        super().__init__(original.ie, original.logger, original.settings)
        self.scratch = scratch

    def _iter_script_sources(self):
        yield ScriptSource.PYPACKAGE, self._pypackage_source

    def _get_env_options(self):
        env = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "PATH")
            if k in os.environ
        }
        return dict(
            env,
            DENO_DIR=self.scratch,
            DENO_NO_UPDATE_CHECK="1",
            TEMP=self.scratch,
            TMP=self.scratch,
            TMPDIR=self.scratch,
        )


class SiteSession(YoutubeDL):
    def __init__(self, transport, **options):
        # Each call runs in a fresh worker. The Python API normally loads
        # user-installed plugins even when auto_init is False.
        plugin_dirs.value = []
        self.transport = transport
        self.boundary_error = None
        logger = logging.getLogger(__name__ + ".extractor")
        logger.disabled = True  # Upstream diagnostics can contain signed delivery URLs.
        super().__init__(
            {
                "quiet": True,
                "logger": logger,
                "cachedir": False,
                "geo_bypass": False,
                "noplaylist": True,
                "remote_components": [],
                "js_runtimes": {},
                **options,
            },
            auto_init=False,
        )
        self.cookiejar = transport.cookiejar

    def urlopen(self, request):
        if self.boundary_error:
            raise self.boundary_error
        if isinstance(request, str):
            request = Request(request)
        try:
            try:
                response = self.transport.open(
                    request.url,
                    headers=HTTPHeaderDict(
                        self.params["http_headers"], request.headers
                    ),
                    method=request.method,
                    data=request.data,
                    max_response_bytes=METADATA_BYTES,
                )
            except HTTPError as exc:
                response = exc
            # Read here so the transport's policy/size exceptions reach the
            # worker even when yt-dlp treats a missing player client as optional.
            with response:
                payload = response.read()  # DownloadHTTP bounds this before allocation.
                headers = response.headers
                if (
                    headers.get("Content-Encoding", "").lower() == "gzip"
                    and request.method != "HEAD"
                ):
                    # Some public pages send gzip even with Accept-Encoding: identity.
                    # Bound the expanded page separately from the charged wire bytes.
                    try:
                        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as compressed:
                            payload = compressed.read(METADATA_BYTES + 1)
                    except (EOFError, OSError, zlib.error):
                        raise ToolError(
                            "invalid_output",
                            "The video site's compressed metadata is incomplete.",
                        ) from None
                    headers = copy(headers)
                    del headers["Content-Encoding"]
                    if "Content-Length" in headers:
                        del headers["Content-Length"]
                    headers["Content-Length"] = str(len(payload))
                if len(payload) > METADATA_BYTES:
                    raise ToolError(
                        "size_limit", "The video metadata exceeds its size limit."
                    )
                adapted = Response(
                    io.BytesIO(payload), response.url, headers, response.status
                )
            if adapted.status >= 400:
                raise ExtractorHTTPError(adapted)
            return adapted
        except ToolError as exc:
            self.boundary_error = exc
            raise
        except (OSError, HTTPException) as exc:
            raise TransportError("The video site request failed.") from exc


class YoutubeSession(SiteSession):
    def __init__(self, transport, deno):
        super().__init__(
            transport,
            js_runtimes={"deno": {"path": deno}},
            extractor_args={"youtube": {"skip": ["hls", "dash", "translated_subs"]}},
        )


def _restricted():
    return ToolError(
        "source_restricted",
        "The site restricts access or downloads for this video.",
    )


def _unavailable():
    return ToolError(
        "source_unavailable", "This video has been removed or is unavailable."
    )


def _incompatible():
    return ToolError(
        "unsupported_format",
        "The site did not offer a complete, compatible SDR H.264 MP4 with the original audio.",
    )


def _expired():
    return ToolError(
        "download_expired",
        "The video delivery link expired or was refused.",
        "Retry the public video URL to request a fresh link.",
        retryable=True,
    )


def _network_failure():
    return ToolError(
        "download_failed",
        "The connection to the video site could not complete the download.",
        retryable=True,
    )


def _invalid_media():
    return ToolError(
        "invalid_output",
        "The delivered MP4 is incomplete or disagrees with its media properties.",
    )


def _size_limit():
    return ToolError(
        "size_limit",
        "The video exceeds the configured transfer, output or pixel limit.",
    )


def _extraction_error(error):
    # Extractor messages can contain cookies or signed URLs. Classify the
    # pinned extractor's messages and return only application-owned text.
    message = re.sub(r"https?://\S+", "", str(error), flags=re.IGNORECASE).casefold()
    if isinstance(error, GeoRestrictedError) or any(
        word in message
        for word in (
            "sign in",
            "login",
            "private",
            "members-only",
            "members only",
            "subscriber",
            "premium",
            "your country",
            "age-restricted",
            "confirm your age",
            "captcha",
        )
    ):
        return _restricted()
    if any(
        word in message
        for word in ("drm", "no video formats", "no formats", "premiere", "live event")
    ):
        return _incompatible()
    cause = getattr(error, "cause", None)
    if isinstance(cause, ExtractorHTTPError):
        if cause.status in (404, 410):
            return _unavailable()
        if cause.status in (401, 403):
            return _restricted()
    if any(
        word in message
        for word in (
            "unavailable",
            "removed",
            "not available",
            "no longer available",
            "does not exist",
        )
    ):
        return _unavailable()
    return _network_failure()


class PublicYoutubeIE(YoutubeIE):
    def __init__(self, session):
        super().__init__(session)
        self.audio_tracks = {}
        self.silent_progressive = set()

    @classmethod
    def ie_key(cls):
        return YoutubeIE.ie_key()

    def _invalid_player_response(self, pr, video_id):
        # yt-dlp's final result uses the ID from the *request*. Require the
        # player to identify every response supplying media, before using it.
        # Stop at access gates before the extractor tries an embedded client.
        if isinstance(pr, dict):
            status = (pr.get("playabilityStatus") or {}).get("status")
            if status in (
                "LOGIN_REQUIRED",
                "AGE_CHECK_REQUIRED",
                "AGE_VERIFICATION_REQUIRED",
            ) or self._is_agegated(pr):
                raise _restricted()
            if data := pr.get("streamingData"):
                if (pr.get("videoDetails") or {}).get(
                    "videoId"
                ) != video_id or status != "OK":
                    raise _unavailable()
                self._observe_tracks(data)
        return super()._invalid_player_response(pr, video_id)

    def _observe_tracks(self, data):
        # The extractor removes watch-page streams before processing device
        # clients. Even a track without a usable URL is evidence of sound.
        if data.get("hlsManifestUrl") or data.get("dashManifestUrl"):
            self.silent_progressive = None
        for group in ("formats", "adaptiveFormats"):
            for raw in data.get(group) or ():
                track = raw.get("audioTrack") or {}
                language = (track.get("id") or "").partition(".")[0]
                key = track.get("id") or track.get("displayName")
                original = "original" in str(track.get("displayName")).lower()
                if key and (original or key not in self.audio_tracks):
                    self.audio_tracks[key] = (language, original)
                if self.silent_progressive is None:
                    continue
                codecs = re.search(r'\bcodecs="([^"]+)"', raw.get("mimeType") or "")
                if (
                    not codecs
                    or parse_codecs(codecs[1]).get("acodec") != "none"
                    or any(
                        raw.get(k)
                        for k in (
                            "audioQuality",
                            "audioChannels",
                            "audioSampleRate",
                            "audioTrack",
                        )
                    )
                ):
                    self.silent_progressive = None
                elif group == "formats" and raw.get("itag"):
                    self.silent_progressive.add(str(raw["itag"]))

    def extract(self, url):
        info = super().extract(url)
        if isinstance(info, dict):
            info["_source_audio_tracks"] = self.audio_tracks
            for fmt in info.get("formats") or ():
                if (
                    self.silent_progressive
                    and fmt.get("acodec") == "none"
                    and fmt.get("format_id") in self.silent_progressive
                ):
                    # The pinned extractor labels even a confirmed, single-track
                    # progressive MP4 as DASH.
                    fmt["container"] = "mp4"
                    fmt["_silent_progressive"] = True
        return info


def _extract(url, transport, deno, scratch):
    with YoutubeSession(transport, deno) as session:
        try:
            extractor = PublicYoutubeIE(session)
            extractor.initialize()
            director = extractor._jsc_director
            provider = PackagedDenoJCP(director.providers["Deno"], scratch)
            director.providers = {provider.PROVIDER_KEY: provider}
            if not provider.is_available():
                raise ToolError(
                    "dependency_unavailable",
                    "Restore the configured Deno runtime for YouTube.",
                )
            # Direct use of the IE returns the original result. No redirect to
            # a trailer, playlist traversal, format testing or downloader runs.
            return extractor.extract(url)
        except YoutubeDLError as exc:
            raise _extraction_error(exc) from None
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            raise ToolError(
                "download_failed", "YouTube returned unreadable video metadata."
            ) from None
        finally:
            if session.boundary_error:
                raise session.boundary_error


def _media_url(url, *, site="youtube"):
    if not isinstance(url, str) or "#" in url:
        return False
    try:
        allowed_host(url, media=True, site=site)
    except ToolError:
        return False
    return True


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number > 0 else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _compatible(fmt, has_audio, original_languages):
    audio = fmt.get("acodec") or ""
    if audio == "none":
        if has_audio or not fmt.get("_silent_progressive"):
            return False
    elif not isinstance(audio, str) or not AAC.fullmatch(audio):
        return False
    note = str(fmt.get("format_note") or "").lower()
    return (
        fmt.get("ext") == "mp4"
        and fmt.get("protocol") in (None, "https")
        and _media_url(fmt.get("url"))
        and not any(
            fmt.get(k)
            for k in ("has_drm", "fragments", "manifest_url", "is_from_start")
        )
        and not str(fmt.get("container")).endswith("_dash")
        and fmt.get("dynamic_range") in (None, "SDR")
        and str(fmt.get("vcodec")).split(".")[0] in ("h264", "avc1", "avc3")
        and (not original_languages or fmt.get("language") in original_languages)
        and not any(mark in note for mark in ("damaged", "dubbed", "descriptive"))
    )


def _expires_at(url):
    match = re.search(r"(?:^|&)expire=(\d{1,15})(?:&|$)", urlsplit(url).query)
    return int(match[1]) if match else None


def _choose_format(info, video_id, context, byte_limit):
    page = f"https://www.youtube.com/watch?v={video_id}"
    if (
        not isinstance(info, dict)
        or info.get("_type", "video") != "video"
        or info.get("id") != video_id
        or info.get("webpage_url", page) != page
    ):
        raise ToolError("unsupported_format", "Supply one individual YouTube video.")
    if not info.get("availability"):
        raise ToolError(
            "source_unavailable", "YouTube could not confirm that this video is public."
        )
    if info["availability"] != "public" or _number(info.get("age_limit")) >= 18:
        raise _restricted()
    if info.get("live_status") not in ("not_live", "was_live") or info.get("is_live"):
        raise ToolError("unsupported_format", "Choose a finished YouTube video.")
    if info.get("has_drm"):
        raise _incompatible()
    formats = [f for f in (info.get("formats") or ()) if isinstance(f, dict)]
    # An adaptive audio rendition in any codec is evidence the video has
    # sound. Never substitute a higher-resolution, picture-only stream.
    has_audio = any(f.get("acodec") != "none" for f in formats)
    marked_languages = {
        f["language"]
        for f in formats
        if f.get("language") and f.get("language_preference") == 10
    }
    tracks = info.get("_source_audio_tracks", {})
    original_languages = marked_languages | {
        lang for lang, original in tracks.values() if lang and original
    }
    track_counts = Counter(lang for lang, _ in tracks.values())
    languages = {
        f["language"]
        for f in formats
        if f.get("language") and f.get("acodec") != "none"
    }
    languages.update(lang for lang in track_counts if lang)
    multiple_tracks = len(tracks) > 1 or len(languages) > 1
    if multiple_tracks and not (
        original_languages or any(original for _, original in tracks.values())
    ):
        raise _incompatible()
    eligible = []
    oversized = stale = False
    for fmt in formats:
        if not _compatible(fmt, has_audio, original_languages):
            continue
        # Two same-language tracks can still carry different audio (e.g.
        # commentary). Require the rendition marked original in that case.
        if (
            multiple_tracks
            and (not original_languages or track_counts[fmt.get("language")] > 1)
            and fmt.get("language_preference") != 10
        ):
            continue
        size = fmt.get("filesize")
        if size is not None and (type(size) is not int or size <= 0):
            continue
        pixels = _number(fmt.get("width")) * _number(fmt.get("height"))
        if (
            pixels > context.max_pixels
            or _number(fmt.get("filesize")) > byte_limit
            or byte_limit <= 0
        ):
            oversized = True
            continue
        expires = _expires_at(fmt["url"])
        if expires is not None and expires <= max(
            time.time(), _number(fmt.get("available_at"))
        ):
            stale = True
            continue
        quality = (
            bool(fmt.get("filesize"))
            or _number(fmt.get("filesize_approx")) <= byte_limit,
            pixels,
            _number(fmt.get("fps")),
            _number(fmt.get("tbr")),
        )
        eligible.append((quality, fmt))
    if eligible:
        return max(eligible, key=lambda candidate: candidate[0])[1]
    if oversized:
        raise _size_limit()
    if stale:
        raise _expired()
    raise _incompatible()


def _content_length(headers):
    value = headers.get("Content-Length")
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{1,20}", value):
        raise _invalid_media()
    return int(value)


def _copy_media(transport, fmt, output, limit, *, site="youtube", referer=None):
    url = fmt["url"]
    available = _number(fmt.get("available_at"))
    expires = _expires_at(url)
    if expires is not None and expires <= available:
        raise _expired()
    # The upstream downloader honors the player's availability time. This wait
    # runs inside the supervised worker, within the same deadline as the copy.
    while (delay := available - time.time()) > 0:
        time.sleep(min(delay, 60))
    total = fmt.get("filesize") or None
    written = 0
    validator = None
    while True:
        if expires is not None and time.time() >= expires:
            raise _expired()
        end = min(written + RANGE_BYTES, total or limit) - 1
        headers = {
            "User-Agent": std_headers["User-Agent"],
            "Accept-Encoding": "identity",
            "Range": f"bytes={written}-{end}",
        }
        if referer:
            headers["Referer"] = referer
        if validator:
            headers["If-Range"] = validator
        with transport.open(url, headers=headers, media=True) as response:
            if (
                not _media_url(response.url, site=site)
                or response.headers.get("Content-Encoding", "identity").lower()
                != "identity"
            ):
                raise _invalid_media()
            length = _content_length(response.headers)
            if length is not None and length > limit - written:
                raise _size_limit()
            if response.status == 206:
                field = response.headers.get("Content-Range") or ""
                match = re.fullmatch(
                    r"bytes (\d{1,20})-(\d{1,20})/(\d{1,20})", field, re.ASCII
                )
                if not match:
                    raise _invalid_media()
                first, last, size = map(int, match.groups())
                if (
                    first != written
                    or not first <= last <= end
                    or last >= size
                    or (total is not None and total != size)
                    or (length is not None and length != last - first + 1)
                ):
                    raise _invalid_media()
                if size > limit:
                    raise _size_limit()
                total, length = size, last - first + 1
            elif (
                response.status != 200
                or written
                or response.headers.get("Content-Range")
                or (total is not None and length is not None and total != length)
            ):
                raise _invalid_media()
            current_tag = response.headers.get("ETag")
            if validator and current_tag and current_tag != validator:
                raise _invalid_media()
            if current_tag and current_tag.startswith('"'):
                validator = current_tag
            start = written
            while chunk := response.read(64 << 10):
                written += len(chunk)
                if written > limit:
                    raise _size_limit()
                if (length is not None and written - start > length) or (
                    total is not None and written > total
                ):
                    raise _invalid_media()
                output.write(chunk)
            if length is not None and written - start != length:
                raise _invalid_media()
            if response.status == 200:
                if not written or (total is not None and written != total):
                    raise _invalid_media()
                return
            if written == total:
                return


def _decode(context, output, declared_frames, endpoints):
    command = [
        context.engines["ffmpeg"],
        "-nostdin",
        "-nostats",
        "-v",
        "error",
        "-xerror",
        "-abort_on",
        "empty_output_stream",
        "-max_error_rate",
        "0",
        "-progress",
        "pipe:1",
        "-stats_period",
        "3600",
        *file_input("mov"),
        "-err_detect",
        "explode",
        "-max_pixels",
        str(context.max_pixels),
        "-i",
        output,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-fps_mode",
        "passthrough",
        "-f",
        "null",
        "-",
    ]
    with engine_output(command) as progress:
        values = dict(line.rstrip().split(b"=", 1) for line in progress if b"=" in line)
    frames = _number(values.get(b"frame"))
    end = _number(values.get(b"out_time_us")) / 1_000_000
    if (
        values.get(b"progress") != b"end"
        or not frames
        or frames != declared_frames
        # Different FFmpeg versions report different mapped streams here.
        or not any(abs(end - expected) <= 1 for expected in endpoints)
    ):
        raise _invalid_media()


def _check_sample_sizes(stream, start, end, path, max_pixels):
    # Check the coded MP4 dimensions before ffprobe opens its decoder. The
    # engine pixel limit also checks the dimensions in the H.264 bitstream.
    if path:
        for name, body, stop in boxes(stream, start, end):
            if name == path[0]:
                _check_sample_sizes(stream, body, stop, path[1:], max_pixels)
        return
    if end - start < 8:
        raise _invalid_media()
    for kind, body, stop in boxes(stream, start + 8, end):  # stsd flags and entry count
        if kind in (b"avc1", b"avc3"):
            if stop - body < 28:
                raise _invalid_media()
            stream.seek(body + 24)
            width = int.from_bytes(stream.read(2), "big")
            height = int.from_bytes(stream.read(2), "big")
            if width * height > max_pixels:
                raise _size_limit()


def _playback_timing(data, streams):
    duration = _number(data.get("format", {}).get("duration"))
    try:
        origin = float(data["format"].get("start_time", 0))
        endpoints = []
        for stream in streams:
            span = _number(stream.get("duration"))
            declared = _number(stream.get("nb_frames"))
            if (
                not span
                or not declared
                or declared != _number(stream.get("nb_read_packets"))
            ):
                raise _invalid_media()
            # Progress in the null muxer is relative to the demuxer's start.
            end = float(stream.get("start_time", origin)) - origin + span
            if not math.isfinite(end) or end <= 0:
                raise _invalid_media()
            endpoints.append(end)
    except (KeyError, TypeError, ValueError, OverflowError):
        raise _invalid_media() from None
    last = max(endpoints)
    if not duration or not any(
        abs(duration - end) <= 1 for end in (last, origin + last)
    ):
        raise _invalid_media()
    return duration, endpoints


def _verify(output, info, fmt, context):
    # The MOV demuxer accepts several containers and can report headers from
    # an incomplete mdat. Check the MP4 brand and every top-level box extent.
    with output.open("rb") as stream:
        seen = set()
        for name, body, end in boxes(stream, 0, output.stat().st_size):
            if name == b"ftyp":
                stream.seek(body)
                if name in seen or end - body < 8 or stream.read(4) not in MP4_BRANDS:
                    raise _incompatible()
            if name == b"moof":
                raise _incompatible()
            if name == b"moov":
                if name in seen:
                    raise _invalid_media()
                _check_sample_sizes(
                    stream,
                    body,
                    end,
                    (b"trak", b"mdia", b"minf", b"stbl", b"stsd"),
                    context.max_pixels,
                )
            if name in (b"ftyp", b"moov", b"mdat"):
                seen.add(name)
        if not {b"ftyp", b"moov", b"mdat"}.issubset(seen):
            raise _invalid_media()
    data = probe(
        context,
        output,
        "mov",
        "format=start_time,duration:stream=codec_type,codec_name,codec_tag_string,width,height,"
        "color_space,color_transfer,color_primaries,start_time,duration,nb_frames,nb_read_packets,sample_rate,channels:"
        "stream_disposition=attached_pic:stream_side_data=side_data_type:stream_tags=language",
        max_pixels=context.max_pixels,
        count_packets=True,
    )
    streams = data.get("streams", [])
    kinds = sorted((s.get("codec_type", ""), s.get("codec_name", "")) for s in streams)
    expected = (
        [("video", "h264")]
        if fmt["acodec"] == "none"
        else [("audio", "aac"), ("video", "h264")]
    )
    if kinds != expected:
        raise _invalid_media()
    video = next(s for s in streams if s["codec_type"] == "video")
    if (
        video.get("disposition", {}).get("attached_pic")
        or video.get("codec_tag_string") not in ("avc1", "avc3")
        or video.get("color_transfer") in ("smpte2084", "arib-std-b67")
        or video.get("color_primaries") == "bt2020"
        or video.get("color_space") in ("bt2020nc", "bt2020c")
        or any(
            "hdr" in s.get("side_data_type", "").lower()
            or "Mastering display" in s.get("side_data_type", "")
            for s in video.get("side_data_list", [])
        )
    ):
        raise _incompatible()
    width, height = video.get("width", 0), video.get("height", 0)
    if width * height > context.max_pixels:
        raise _size_limit()
    if (
        min(width, height) <= 0
        or (fmt.get("width") and fmt["width"] != width)
        or (fmt.get("height") and fmt["height"] != height)
    ):
        raise _invalid_media()
    duration, endpoints = _playback_timing(data, streams)
    if (
        info.get("duration") is not None
        and abs(duration - _number(info["duration"])) > 1
    ):
        raise _invalid_media()  # YouTube can round watch-page durations to whole seconds.
    props = {
        "width_px": width,
        "height_px": height,
        "duration_ms": round(duration * 1000, 3),
        "video_codec": "h264",
        "audio_codec": None,
    }
    for audio in (s for s in streams if s["codec_type"] == "audio"):
        channels, rate = (
            audio.get("channels", 0),
            int(_number(audio.get("sample_rate"))),
        )
        if (
            audio.get("codec_tag_string") != "mp4a"
            or min(channels, rate) <= 0
            or (fmt.get("asr") and fmt["asr"] != rate)
            or (fmt.get("audio_channels") and fmt["audio_channels"] != channels)
        ):
            raise _invalid_media()
        props.update(audio_codec="aac", channels=channels, sample_rate_hz=rate)
        language = audio.get("tags", {}).get("language", "und")
        if language != "und" and re.fullmatch(r"[a-z]{3}", language):
            props["audio_language"] = language
    _decode(context, output, _number(video.get("nb_frames")), endpoints)
    return props


def _save_youtube(post, transport, output, context):
    if not context.engines.get("deno"):
        raise ToolError(
            "dependency_unavailable", "YouTube downloads need Deno 2.3 or later."
        )
    with TemporaryDirectory(prefix=".deno-", dir=output.parent) as scratch:
        info = _extract(post.url, transport, context.engines["deno"], scratch)
    limit = min(context.max_output_bytes, transport.remaining_bytes)
    fmt = _choose_format(info, post.id, context, limit)
    with output.open("xb") as destination:
        _copy_media(transport, fmt, destination, limit)
    return _verify(output, info, fmt, context)


def _save_direct(post, info, formats, transport, output, context):
    if info.get("id") != post.id or info.get("_type", "video") != "video":
        raise _unavailable()
    if info.get("has_drm") or info.get("is_live"):
        raise _incompatible()
    failure = _incompatible()
    for fmt in formats:
        # Some direct renditions omit codec names. In that case the complete
        # local file must pass the same verification before it is published.
        audio = fmt.get("acodec")
        if (
            not _media_url(fmt.get("url"), site=post.site)
            or fmt.get("ext") not in (None, "mp4")
            or fmt.get("protocol") not in (None, "https")
            or any(fmt.get(k) for k in ("has_drm", "fragments", "manifest_url"))
            or fmt.get("dynamic_range") not in (None, "SDR")
            or any(
                mark in str(fmt.get("format_note") or "").lower()
                for mark in ("dubbed", "descriptive", "damaged")
            )
            or str(fmt.get("vcodec") or "h264").split(".")[0]
            not in ("avc1", "avc3", "h264")
            or (audio == "none" and info.get("has_audio") is not False)
            or (audio not in (None, "none") and not AAC.fullmatch(str(audio)))
        ):
            continue
        limit = min(context.max_output_bytes, transport.remaining_bytes)
        if (
            limit <= 0
            or _number(fmt.get("filesize")) > limit
            or _number(fmt.get("width")) * _number(fmt.get("height"))
            > context.max_pixels
        ):
            failure = _size_limit()
            continue
        with output.open("xb") as destination:
            _copy_media(transport, fmt, destination, limit, site=post.site)
        try:
            return _verify(output, info, {**fmt, "acodec": audio or "aac"}, context)
        except ToolError as exc:
            if exc.code not in ("invalid_file", "invalid_output", "unsupported_format"):
                raise
            failure = _invalid_media() if exc.code == "invalid_file" else exc
            output.unlink()
    raise failure


def _save_site(post, transport, output, context):
    with SiteSession(transport) as session:
        try:
            if post.site == "bilibili":
                from . import bilibili_download

                info, fmt = bilibili_download.download(
                    post,
                    session,
                    transport,
                    output,
                    context,
                    partial(_copy_media, site=post.site),
                )
                return _verify(output, info, fmt, context)
            from . import social_direct

            info, formats = social_direct.extract(post, session)
            if session.boundary_error:
                raise session.boundary_error
            return _save_direct(post, info, formats, transport, output, context)
        except YoutubeDLError as exc:
            raise _extraction_error(exc) from None
        except TransportError:
            raise _network_failure() from None
        except (
            AttributeError,
            IndexError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
        ):
            raise ToolError(
                "download_failed", "The site returned unreadable video metadata."
            ) from None
        finally:
            if session.boundary_error:
                raise session.boundary_error


def run(operation, source, output, arguments, context):
    if operation != "video_download" or source is not None:
        raise ToolError("invalid_arguments", URL_HINT)
    post = video_post(arguments.get("url"))
    transport = DownloadHTTP(
        context.max_download_bytes, site=post.site, cookiejar=YoutubeDLCookieJar()
    )
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    complete = False
    try:
        save = _save_youtube if post.site == "youtube" else _save_site
        properties = save(post, transport, output, context)
        complete = True
        return Product(properties, "yt-dlp", __version__)
    except HTTPError as exc:
        exc.close()
        if exc.code in (401, 403, 404, 410):
            raise _expired() from None
        raise _network_failure() from None
    except (URLError, HTTPException, TimeoutError, ConnectionError, ssl.SSLError):
        raise _network_failure() from None
    except ToolError as exc:
        if exc.code == "invalid_file":
            raise _invalid_media() from None
        raise
    finally:
        if not complete:
            output.unlink(missing_ok=True)
