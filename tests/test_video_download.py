"""Exercise the pinned extractor against a local watch page, player API and MP4."""

import io
import json
import re
import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest

from a_toolbox.contracts import ToolError, WorkerContext

pytest.importorskip("yt_dlp")
pytest.importorskip("yt_dlp_ejs")
from a_toolbox.providers import download_http, video_download
from a_toolbox.providers.media import run as media_run

VIDEO_ID = "Fixture1234"
PAGE = f"https://www.youtube.com/watch?v={VIDEO_ID}"
MEDIA = "https://rr1.fixture.googlevideo.com/videoplayback?sig=private-delivery-token"
FIXTURE = Path(__file__).parent / "fixtures/spoken/briefing.mp4"


class Response(io.BytesIO):
    def __init__(self, url, body, headers=None, status=200):
        super().__init__(body)
        self.url = url
        self.headers = headers or {}
        self.status = status
        self.reason = None

    def geturl(self):
        return self.url


class Site:
    def __init__(self, body):
        self.body = body
        self.requests = []
        self.error = None
        self.watch_player = None
        self.player = {
            "playabilityStatus": {"status": "OK"},
            "videoDetails": {
                "videoId": VIDEO_ID,
                "title": "Fixture",
                "lengthSeconds": "14",
                "isLiveContent": False,
                "isPrivate": False,
            },
            "microformat": {
                "playerMicroformatRenderer": {"isUnlisted": False, "isFamilySafe": True}
            },
            "streamingData": {
                "formats": [
                    {
                        "itag": 18,
                        "url": MEDIA,
                        "mimeType": 'video/mp4; codecs="avc1.42001E, mp4a.40.2"',
                        "quality": "medium",
                        "qualityLabel": "136p",
                        "fps": 12,
                        "width": 240,
                        "height": 136,
                        "audioChannels": 1,
                        "audioSampleRate": "16000",
                        "contentLength": str(len(body)),
                    }
                ]
            },
        }

    def open(self, request, *, timeout):
        url = request.full_url
        path = urlsplit(url).path
        self.requests.append((path, request.get_method(), request.get_header("Range")))
        if path == "/watch":
            data = {"contents": {"twoColumnWatchNextResults": {"results": {}}}}
            html = (
                f"<html><script>var ytInitialData = {json.dumps(data)}; "
                f"var ytInitialPlayerResponse = {json.dumps(self.watch_player or self.player)};</script></html>"
            )
            return Response(url, html.encode(), {"Content-Type": "text/html"})
        if path == "/tv":
            return Response(url, b"<html><script>ytcfg.set({});</script></html>")
        if path == "/youtubei/v1/player":
            assert json.loads(request.data)["videoId"] == VIDEO_ID
            return Response(
                url,
                json.dumps(self.player).encode(),
                {"Content-Type": "application/json"},
            )
        assert url == MEDIA
        if self.error:
            raise HTTPError(url, self.error, "Delivery denied", {}, Response(url, b""))
        start, end = map(
            int,
            re.fullmatch(r"bytes=(\d+)-(\d+)", request.get_header("Range")).groups(),
        )
        end = min(end, len(self.body) - 1)
        piece = self.body[start : end + 1]
        return Response(
            url,
            piece,
            {
                "Content-Length": str(len(piece)),
                "Content-Range": f"bytes {start}-{end}/{len(self.body)}",
                "ETag": '"fixture"',
            },
            206,
        )


@pytest.fixture
def site(monkeypatch):
    fixture = Site(FIXTURE.read_bytes())
    monkeypatch.setattr(download_http, "build_opener", lambda *_: fixture)
    # This unencrypted fixture needs no player JavaScript. The Deno invocation
    # and installed EJS assets are exercised independently below.
    monkeypatch.setattr(video_download.PackagedDenoJCP, "is_available", lambda _: True)
    monkeypatch.setattr(video_download, "RANGE_BYTES", 32 << 10)
    return fixture


@pytest.fixture
def context(settings):
    engines = {name: settings.executable(name) for name in ("ffmpeg", "ffprobe")}
    if not all(engines.values()):
        pytest.skip("The media verification fixture needs FFmpeg and ffprobe.")
    return WorkerContext(
        {**engines, "deno": "unused-by-fixture"},
        {},
        1_000_000,
        200_000,
        max_download_bytes=260_000,
    )


def download(folder, context):
    return video_download.run(
        "video_download", None, folder / "result.mp4", {"url": PAGE}, context
    )


def test_watch_page_to_original_file_and_frame(tmp_path, site, context):
    product = download(tmp_path, context)
    output = tmp_path / "result.mp4"
    assert output.read_bytes() == site.body
    assert list(tmp_path.iterdir()) == [output]
    assert product.engine == "yt-dlp" and product.version
    assert product.properties == {
        "video_codec": "h264",
        "audio_codec": "aac",
        "width_px": 240,
        "height_px": 136,
        "duration_ms": 14000,
        "channels": 1,
        "sample_rate_hz": 16000,
    }
    assert ("/watch", "GET", None) in site.requests and (
        "/youtubei/v1/player",
        "POST",
        None,
    ) in site.requests
    assert [r for path, _, r in site.requests if path == "/videoplayback"] == [
        "bytes=0-32767",
        "bytes=32768-65535",
        "bytes=65536-98303",
        "bytes=98304-108344",
    ]
    frame = media_run(
        "video_frame", output, tmp_path / "frame.png", {"time_ms": 0}, context
    )
    assert (frame.properties["width_px"], frame.properties["height_px"]) == (240, 136)


@pytest.mark.parametrize(
    "adaptive", [None, "picture_only", "unavailable_audio", "watch_page_audio"]
)
def test_only_an_explicitly_silent_progressive_file_can_omit_sound(
    tmp_path, site, context, adaptive
):
    site.body = FIXTURE.with_name("flash-pan.mp4").read_bytes()
    site.player["videoDetails"]["lengthSeconds"] = "3"
    video = site.player["streamingData"]["formats"][0]
    video.update(
        mimeType='video/mp4; codecs="avc1.42001e"', contentLength=str(len(site.body))
    )
    del video["audioChannels"], video["audioSampleRate"]
    if adaptive == "picture_only":
        site.player["streamingData"] = {"adaptiveFormats": [video]}
    elif adaptive in ("unavailable_audio", "watch_page_audio"):
        # The audio URL is missing from this player response. Its track still
        # proves the original video has sound even if yt-dlp cannot offer it.
        player = site.player
        if adaptive == "watch_page_audio":
            site.watch_player = deepcopy(player)
            player = site.watch_player
        player["streamingData"]["adaptiveFormats"] = [
            {
                "itag": 140,
                "mimeType": 'audio/mp4; codecs="mp4a.40.2"',
                "audioChannels": 1,
            }
        ]
    if adaptive is None:
        product = download(tmp_path, context)
        assert product.properties["audio_codec"] is None
        assert (tmp_path / "result.mp4").read_bytes() == site.body
    else:
        with pytest.raises(ToolError) as error:
            download(tmp_path, context)
        assert error.value.code == "unsupported_format"
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("alternate_id", ["fr.2", "en.2"])
def test_selects_original_audio_when_a_larger_alternate_is_available(
    tmp_path, site, context, alternate_id
):
    original = site.player["streamingData"]["formats"][0]
    original["audioTrack"] = {"id": "en.1", "displayName": "English original"}
    site.player["streamingData"]["formats"].append(
        {
            **original,
            "width": 1280,
            "height": 720,
            "url": MEDIA + "&track=fr",
            "audioTrack": {
                "id": alternate_id,
                "displayName": "Alternate",
                "audioIsDefault": True,
            },
        }
    )
    # The fixture's transport serves only the original delivery URL.
    assert download(tmp_path, context).properties["audio_codec"] == "aac"
    assert (tmp_path / "result.mp4").read_bytes() == site.body


@pytest.mark.parametrize(
    "alternate_id,page_only", [("fr.2", False), ("en.2", False), ("fr.2", True)]
)
def test_multiple_audio_tracks_require_an_identifiable_original(
    tmp_path, site, context, alternate_id, page_only
):
    base = site.player["streamingData"]["formats"][0]
    base["audioTrack"] = {"id": "en.1", "displayName": "English"}
    other = {
        **base,
        "width": 1280,
        "height": 720,
        "url": MEDIA + "&track=alternate",
        "audioTrack": {
            "id": alternate_id,
            "displayName": "Alternate",
            "audioIsDefault": True,
        },
    }
    if page_only:
        site.watch_player = deepcopy(site.player)
        site.player["streamingData"]["formats"] = [other]
    else:
        site.player["streamingData"]["formats"].append(other)
    with pytest.raises(ToolError) as error:
        download(tmp_path, context)
    assert error.value.code == "unsupported_format"
    assert not any(path == "/videoplayback" for path, _, _ in site.requests)


def test_rejects_dub_when_watch_pages_original_track_is_missing(
    tmp_path, site, context
):
    site.watch_player = deepcopy(site.player)
    site.watch_player["streamingData"]["formats"][0]["audioTrack"] = {
        "id": "en.1",
        "displayName": "English original",
    }
    site.player["streamingData"]["formats"][0]["audioTrack"] = {
        "id": "fr.2",
        "displayName": "French",
        "audioIsDefault": True,
    }
    with pytest.raises(ToolError) as error:
        download(tmp_path, context)
    assert error.value.code == "unsupported_format"
    assert not any(path == "/videoplayback" for path, _, _ in site.requests)


def test_mp4_coded_pixel_budget_precedes_probe_and_decode(tmp_path, site, context):
    from dataclasses import replace

    video = site.player["streamingData"]["formats"][0]
    video.update(width=16, height=16)
    with pytest.raises(ToolError) as error:
        download(tmp_path, replace(context, max_pixels=1000))
    assert error.value.code == "size_limit"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "change,code",
    [
        ("login", "source_restricted"),
        ("private", "source_restricted"),
        ("unlisted", "source_restricted"),
        ("removed", "source_unavailable"),
        ("live", "unsupported_format"),
        ("trailer", "unsupported_format"),
        ("different_id", "source_unavailable"),
        ("missing_id", "source_unavailable"),
        ("expired", "download_expired"),
        ("status", "download_expired"),
        ("size", "size_limit"),
        ("metadata_budget", "size_limit"),
        ("wrong_duration", "invalid_output"),
        ("wrong_width", "invalid_output"),
        ("wrong_audio", "invalid_output"),
        ("truncated", "invalid_output"),
    ],
)
def test_failure_cleans_staging_without_delivery_credentials(
    tmp_path, site, context, change, code
):
    from dataclasses import replace

    if change == "login":
        site.player["playabilityStatus"] = {
            "status": "LOGIN_REQUIRED",
            "reason": "Please sign in",
        }
    elif change == "private":
        site.player["videoDetails"]["isPrivate"] = True
    elif change == "unlisted":
        site.player["microformat"]["playerMicroformatRenderer"]["isUnlisted"] = True
    elif change == "removed":
        site.player = {
            "playabilityStatus": {
                "status": "ERROR",
                "reason": f"Video unavailable {MEDIA}",
            }
        }
    elif change == "live":
        site.player["videoDetails"].update(isLive=True, isLiveContent=True)
    elif change == "trailer":
        site.player["playabilityStatus"]["errorScreen"] = {
            "playerLegacyDesktopYpcTrailerRenderer": {"trailerVideoId": "Trailer1234"}
        }
    elif change == "different_id":
        site.player["videoDetails"]["videoId"] = "Another1234"
    elif change == "missing_id":
        del site.player["videoDetails"]["videoId"]
    elif change == "expired":
        site.player["streamingData"]["formats"][0]["url"] += "&expire=1000"
    elif change == "status":
        site.error = 403
    elif change == "size":
        context = replace(context, max_output_bytes=16)
    elif change == "metadata_budget":
        context = replace(context, max_download_bytes=10)
    elif change == "wrong_duration":
        site.player["videoDetails"]["lengthSeconds"] = "17"
    elif change == "wrong_width":
        site.player["streamingData"]["formats"][0]["width"] = 230
    elif change == "wrong_audio":
        site.player["streamingData"]["formats"][0]["audioSampleRate"] = "44100"
    elif change == "truncated":
        site.body = site.body[:-1]
        site.player["streamingData"]["formats"][0]["contentLength"] = str(
            len(site.body)
        )
    with pytest.raises(ToolError) as error:
        download(tmp_path, context)
    assert error.value.code == code
    assert "private-delivery-token" not in json.dumps(error.value.as_dict())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("kind", ["v", "a"])
def test_corrupt_packet_with_intact_mp4_headers_fails_full_decode(
    tmp_path, site, context, kind
):
    packet_list = subprocess.check_output(
        [
            context.engines["ffprobe"],
            "-v",
            "error",
            "-select_streams",
            f"{kind}:0",
            "-show_packets",
            "-show_entries",
            "packet=pos,size",
            "-of",
            "json",
            str(FIXTURE),
        ]
    )
    packet = json.loads(packet_list)["packets"][50]
    pos = int(packet["pos"])
    assert int(packet["size"]) > 4
    # Break the H.264 length prefix, or replace a complete AAC access unit.
    corrupt = b"\xff" * 4 if kind == "v" else bytes(int(packet["size"]))
    site.body = site.body[:pos] + corrupt + site.body[pos + len(corrupt) :]
    with pytest.raises(ToolError) as error:
        download(tmp_path, context)
    assert error.value.code == "invalid_output"
    assert not list(tmp_path.iterdir())


def test_missing_final_audio_chunk_with_intact_movie_length(tmp_path, site, context):
    data = bytearray(site.body)
    # This fixed MP4 stores a 32-bit chunk offset table after the audio
    # handler. Move only its last audio chunk outside the file's extent.
    table = data.index(b"stco", data.index(b"soun"))
    count = int.from_bytes(data[table + 8 : table + 12], "big")
    offset = table + 12 + 4 * (count - 1)
    assert 0 < int.from_bytes(data[offset : offset + 4], "big") < len(data)
    data[offset : offset + 4] = (len(data) + 10).to_bytes(4, "big")
    site.body = bytes(data)
    with pytest.raises(ToolError) as error:
        download(tmp_path, context)
    assert error.value.code == "invalid_output"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "frames,end,valid",
    [
        (168, 12_258_000, True),
        (168, 14_000_000, True),
        (168, 6_000_000, False),
        (120, 12_258_000, False),
    ],
)
def test_null_muxer_progress_can_finish_on_either_verified_stream(
    monkeypatch, context, frames, end, valid
):
    progress = f"frame={frames}\nout_time_us={end}\nprogress=end\n".encode()
    monkeypatch.setattr(video_download, "engine_output", lambda _: io.BytesIO(progress))
    if valid:
        video_download._decode(context, FIXTURE, 168, [14.000, 12.258])
    else:
        with pytest.raises(ToolError) as error:
            video_download._decode(context, FIXTURE, 168, [14.000, 12.258])
        assert error.value.code == "invalid_output"


def test_format_selection_preserves_sound_and_chooses_best_supported_size():
    base = {
        "format_id": "18",
        "ext": "mp4",
        "url": MEDIA,
        "vcodec": "avc1.42001e",
        "acodec": "mp4a.40.2",
        "width": 640,
        "height": 360,
    }
    better = {**base, "format_id": "22", "width": 1280, "height": 720, "filesize": 900}
    bad = [
        {"url": "https://googlevideo.com.example/movie.mp4"},
        {"url": "https://user@rr.googlevideo.com/movie.mp4"},
        {"url": "http://rr.googlevideo.com/media"},
        {"has_drm": True},
        {"dynamic_range": "HDR10"},
        {"fragments": [{"url": MEDIA}]},
        {"protocol": "m3u8_native"},
        {"container": "mp4_dash"},
        {"acodec": "none"},
        {"vcodec": "av01.5"},
        {"acodec": "opus"},
        {"filesize": 1001},
        {"language": "fr", "format_note": "French (dubbed)"},
    ]
    info = {
        "id": VIDEO_ID,
        "availability": "public",
        "live_status": "not_live",
        "formats": [
            base,
            better,
            *[{**base, "width": 1920, "height": 1080, **x} for x in bad],
        ],
    }
    assert (
        video_download._choose_format(
            info, VIDEO_ID, SimpleNamespace(max_pixels=3_000_000), 1000
        )
        is better
    )
    assert (
        video_download._choose_format(
            info, VIDEO_ID, SimpleNamespace(max_pixels=3_000_000), 800
        )
        is base
    )
    assert (
        video_download._choose_format(
            info, VIDEO_ID, SimpleNamespace(max_pixels=500_000), 1000
        )
        is base
    )
    info["formats"] = [
        {**base, "acodec": "none"},
        {**base, "vcodec": "none", "acodec": "opus"},
    ]
    with pytest.raises(ToolError) as error:
        video_download._choose_format(
            info, VIDEO_ID, SimpleNamespace(max_pixels=3_000_000), 1000
        )
    assert error.value.code == "unsupported_format"


@pytest.mark.parametrize(
    "responses",
    [
        [(200, b"abc", {"Content-Length": "8"})],
        [(206, b"aa", {"Content-Range": "bytes 1-2/8"})],
        [(206, b"aa", {"Content-Range": "bytes 0-1/8", "Content-Length": "7"})],
        [(206, b"aa", {"Content-Range": "bytes 0-1/8"}), (200, b"wholefile", {})],
        [
            (206, b"aa", {"Content-Range": "bytes 0-1/8"}),
            (206, b"b", {"Content-Range": "bytes 2-2/7"}),
        ],
        [
            (206, b"aa", {"Content-Range": "bytes 0-1/3", "ETag": '"a"'}),
            (206, b"b", {"Content-Range": "bytes 2-2/3", "ETag": '"b"'}),
        ],
    ],
)
def test_discontinuous_or_malformed_delivery_is_rejected(responses):
    queue = iter(
        Response(MEDIA, body, headers, status) for status, body, headers in responses
    )
    transport = SimpleNamespace(open=lambda *_, **kwargs: next(queue))
    with pytest.raises(ToolError) as error:
        video_download._copy_media(transport, {"url": MEDIA}, io.BytesIO(), 32)
    assert error.value.code == "invalid_output"


def test_unknown_length_full_response_is_bounded():
    def transfer(data, limit):
        output = io.BytesIO()
        transport = SimpleNamespace(open=lambda *_, **kwargs: Response(MEDIA, data))
        video_download._copy_media(transport, {"url": MEDIA}, output, limit)
        return output.getvalue()

    assert transfer(b"abcd", 4) == b"abcd"
    with pytest.raises(ToolError) as error:
        transfer(b"abcd", 3)
    assert error.value.code == "size_limit"


@pytest.mark.parametrize(
    "expires,oversleep,error",
    [(300, 0, None), (110, 0, "download_expired"), (140, 20, "download_expired")],
)
def test_delivery_waits_for_publisher_availability(
    monkeypatch, expires, oversleep, error
):
    now = 100
    events = []

    def sleep(delay):
        nonlocal now
        events.append(("sleep", delay))
        now += delay + oversleep

    def open_media(url, **kwargs):
        events.append(("request", now))
        return Response(url, b"abcd")

    monkeypatch.setattr(
        video_download, "time", SimpleNamespace(time=lambda: now, sleep=sleep)
    )
    fmt = {"url": MEDIA + f"&expire={expires}", "available_at": 130}
    transport = SimpleNamespace(open=open_media)
    if error:
        with pytest.raises(ToolError) as failure:
            video_download._copy_media(transport, fmt, io.BytesIO(), 4)
        assert failure.value.code == error and failure.value.retryable
        assert not any(name == "request" for name, _ in events)
    else:
        video_download._copy_media(transport, fmt, io.BytesIO(), 4)
        assert events == [("sleep", 30), ("request", 130)]


def test_packaged_ejs_and_deno_command(tmp_path, monkeypatch):
    from yt_dlp.cookies import YoutubeDLCookieJar

    video_download.check_runtime()
    with video_download.YoutubeSession(
        SimpleNamespace(cookiejar=YoutubeDLCookieJar()), "configured-deno"
    ) as session:
        ie = video_download.PublicYoutubeIE(session)
        ie.initialize()
        provider = video_download.PackagedDenoJCP(
            ie._jsc_director.providers["Deno"], str(tmp_path)
        )
        assert session.params["remote_components"] == set()
        assert list(session.params["js_runtimes"]) == ["deno"]
        assert not session.params["cachedir"] and session._ies == {}
        assert all(
            script.source is video_download.ScriptSource.PYPACKAGE
            for script in (provider._lib_script, provider._core_script)
        )
        captured = []
        monkeypatch.setattr(
            provider, "_run_deno", lambda stdin, options: captured.extend(options)
        )
        provider._run_js_runtime("console.log(42)")
        assert {
            "--no-remote",
            "--cached-only",
            "--no-npm",
            "--no-prompt",
            "--deny-net",
            "--deny-import",
        } <= set(captured)
        assert not any(arg.startswith("--allow") for arg in captured)
        monkeypatch.setenv("DENO_AUDIT_PERMISSIONS", str(tmp_path.parent / "shared"))
        env = provider._get_env_options()
        assert "DENO_AUDIT_PERMISSIONS" not in env
        assert env["DENO_DIR"] == env["TMPDIR"] == str(tmp_path)


def test_configured_deno_denies_network_to_player(tmp_path, settings):
    from yt_dlp.cookies import YoutubeDLCookieJar
    from yt_dlp.extractor.youtube.jsc.provider import (
        JsChallengeRequest,
        JsChallengeType,
        SigChallengeInput,
    )

    deno = settings.executable("deno")
    if not deno:
        pytest.skip("The live sandbox check needs the configured Deno runtime.")
    with video_download.YoutubeSession(
        SimpleNamespace(cookiejar=YoutubeDLCookieJar()), deno
    ) as session:
        ie = video_download.PublicYoutubeIE(session)
        ie.initialize()
        provider = video_download.PackagedDenoJCP(
            ie._jsc_director.providers["Deno"], str(tmp_path)
        )
        request = JsChallengeRequest(
            JsChallengeType.SIG, SigChallengeInput(PAGE, ["fixture"])
        )
        script = provider._construct_stdin(
            "_result.sig = value => value.toUpperCase();", True, [request]
        )
        output = provider._run_js_runtime(
            script + "\nconsole.log((await Deno.permissions.query({name:'net'})).state)"
        )
        solution, permission = output.splitlines()
        assert json.loads(solution)["responses"] == [
            {"type": "result", "data": {"fixture": "FIXTURE"}}
        ]
        assert permission == "denied"
