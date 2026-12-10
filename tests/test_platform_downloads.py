import gzip
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.response import addinfourl

import pytest

from a_toolbox import video_urls
from a_toolbox.config import Settings
from a_toolbox.contracts import ToolError
from a_toolbox.providers import download_http


@pytest.mark.parametrize(
    "url, site, post_id, canonical",
    [
        (
            "https://youtu.be/HOfdboHvshg?t=1",
            "youtube",
            "HOfdboHvshg",
            "https://www.youtube.com/watch?v=HOfdboHvshg",
        ),
        (
            "https://m.facebook.com/reel/1195289147628387?mibextid=share",
            "facebook",
            "1195289147628387",
            "https://www.facebook.com/reel/1195289147628387/",
        ),
        (
            "https://pinterest.com/pin/video-pin--664281013778109217/?utm_source=app",
            "pinterest",
            "664281013778109217",
            "https://www.pinterest.com/pin/664281013778109217/",
        ),
        (
            "https://bilibili.com/video/BV1vL411G7N7?spm_id_from=333.1",
            "bilibili",
            "BV1vL411G7N7",
            "https://www.bilibili.com/video/BV1vL411G7N7/",
        ),
    ],
)
def test_post_identity_and_canonical_url(url, site, post_id, canonical):
    post = video_urls.video_post(url)
    assert (post.site, post.id, post.url) == (site, post_id, canonical)
    assert video_urls.video_post(canonical) == post


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/watch/?v=42",
        "https://www.facebook.com/reel/42/other",
        "https://www.facebook.com/reel/42/?next=https://example.org",
        "https://www.pinterest.com/name/board/",
        "https://www.pinterest.com/pin/101/#section",
        "https://www.bilibili.com/video/BV1vL411G7N7/?p=2",
        "https://www.bilibili.com/bangumi/play/ep123",
        "https://www.pinterest.com:443/pin/31/",
        "https://user@www.facebook.com/reel/42/",
        "https://facebook.com.example.org/reel/42/",
        "https://www.pinterest.com/pin/３２１/",
        "https://www.bilibili.com/video/BV1vL411G7N7?vd_source=%0a",
        "https://vimeo.com/11721242",
        "https://x.com/x/status/123",
        "https://xhslink.com/abc",
    ],
)
def test_unsupported_and_ambiguous_post_links(url):
    with pytest.raises(ToolError) as failure:
        video_urls.video_post(url)
    assert failure.value.code == "invalid_arguments"
    assert url not in failure.value.message


def test_only_built_in_sites_can_be_configured(tmp_path):
    assert Settings(tmp_path).download_sites == {"youtube", "bilibili"}
    config = tmp_path / "operator.toml"
    config.write_text('[download]\nsites = ["bilibili", "youtube"]\n', encoding="utf-8")
    assert Settings.load(tmp_path, config).download_sites == {"youtube", "bilibili"}
    config.write_text('[download]\nsites = ["example.org"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="download.sites"):
        Settings.load(tmp_path, config)


@pytest.mark.parametrize(
    "site, page, cdn",
    [
        ("facebook", "m.facebook.com", "video.example.fbcdn.net"),
        ("pinterest", "www.pinterest.com", "v1.pinimg.com"),
        ("bilibili", "api.bilibili.com", "upos-sz-mirror.bilivideo.com"),
    ],
)
def test_hosts_are_scoped_to_operation_and_site(site, page, cdn):
    for host, media in ((page, False), (cdn, True)):
        assert (
            download_http.allowed_host(
                "https://" + host + "/file", media=media, site=site
            )
            == host
        )
    for host in (
        page,
        "googlevideo.com",
        "unrelated.akamaized.net",
        cdn + ".example.org",
    ):
        with pytest.raises(ToolError):
            download_http.allowed_host(
                "https://" + host + "/file", media=True, site=site
            )


def test_a_redirect_cannot_switch_the_download_to_another_supported_site(monkeypatch):
    transport = download_http.DownloadHTTP(100, site="facebook")
    requests = []

    def respond(req, **kwargs):
        requests.append(req.full_url)
        headers = Message()
        headers["Location"] = "https://v1.pinimg.com/file.mp4"
        body = addinfourl(BytesIO(), headers, req.full_url, 302)
        raise HTTPError(req.full_url, 302, "redirect", headers, body)

    monkeypatch.setattr(transport._opener, "open", respond)
    with pytest.raises(ToolError) as failure:
        transport.open("https://video.example.fbcdn.net/file.mp4", media=True)
    assert failure.value.code == "unsupported_url" and len(requests) == 1


def test_non_youtube_extractor_uses_only_its_bounded_session(monkeypatch):
    pytest.importorskip("yt_dlp")
    pytest.importorskip("yt_dlp_ejs")
    from yt_dlp.cookies import YoutubeDLCookieJar

    from a_toolbox.providers import video_download

    transport = download_http.DownloadHTTP(
        100, site="pinterest", cookiejar=YoutubeDLCookieJar()
    )
    requests = []

    def reply(req, **kwargs):
        requests.append(req.full_url)
        result = addinfourl(BytesIO(b"pin metadata"), Message(), req.full_url, 200)
        result.reason = "ok"
        return result

    monkeypatch.setattr(transport._opener, "open", reply)
    with video_download.SiteSession(transport) as session:
        assert session.params["js_runtimes"] == {}
        with session.urlopen(
            "https://www.pinterest.com/resource/PinResource/get/"
        ) as response:
            assert response.read() == b"pin metadata"
        with pytest.raises(ToolError):
            session.urlopen("https://api.bilibili.com/other")
    assert len(requests) == 1 and transport.remaining_bytes == 88


def test_bilibili_media_copy_uses_canonical_referer_and_site_policy(monkeypatch):
    pytest.importorskip("yt_dlp")
    pytest.importorskip("yt_dlp_ejs")
    from a_toolbox.providers import video_download

    cdn = "https://video.bilivideo.com/track.m4s"
    page = "https://www.bilibili.com/video/BV1vL411G7N7/"
    transport = download_http.DownloadHTTP(100, site="bilibili")

    def reply(req, **kwargs):
        assert req.get_header("Referer") == page
        result = addinfourl(BytesIO(b"track"), Message(), cdn, 200)
        result.reason = "ok"
        return result

    monkeypatch.setattr(transport._opener, "open", reply)
    output = BytesIO()
    video_download._copy_media(
        transport, {"url": cdn}, output, 8, site="bilibili", referer=page
    )
    assert output.getvalue() == b"track"


@pytest.mark.parametrize("case", ["valid", "oversized", "truncated"])
def test_compressed_metadata_is_bounded_before_and_after_decoding(case, monkeypatch):
    pytest.importorskip("yt_dlp")
    pytest.importorskip("yt_dlp_ejs")
    from yt_dlp.cookies import YoutubeDLCookieJar

    from a_toolbox.providers import video_download

    payload = b"ordinary metadata" if case != "oversized" else b"x" * 2000
    raw = gzip.compress(payload)
    if case == "truncated":
        raw = raw[:-2]
    monkeypatch.setattr(video_download, "METADATA_BYTES", 144)
    transport = download_http.DownloadHTTP(
        512, site="bilibili", cookiejar=YoutubeDLCookieJar()
    )

    def respond(req, **kwargs):
        headers = Message()
        headers["Content-Encoding"] = "gzip"
        headers["Content-Length"] = str(len(raw))
        result = addinfourl(BytesIO(raw), headers, req.full_url, 200)
        result.reason = "ok"
        return result

    monkeypatch.setattr(transport._opener, "open", respond)
    with video_download.SiteSession(transport) as session:
        if case == "valid":
            with session.urlopen("https://www.bilibili.com/") as response:
                assert response.read() == payload
                assert not response.headers.get("Content-Encoding")
                assert int(response.headers["Content-Length"]) == len(payload)
        else:
            with pytest.raises(ToolError) as error:
                session.urlopen("https://www.bilibili.com/")
            assert error.value.code == (
                "size_limit" if case == "oversized" else "invalid_output"
            )
    assert transport.remaining_bytes == 512 - len(raw)
    with pytest.raises(ToolError):
        transport.open("https://example.bilivideo.com/track.m4s", media=True)


def test_direct_candidates_with_unknown_codecs_are_reopened_before_publication(
    settings, tmp_path, monkeypatch
):
    pytest.importorskip("yt_dlp")
    pytest.importorskip("yt_dlp_ejs")
    from a_toolbox.contracts import WorkerContext
    from a_toolbox.providers import video_download

    engines = {name: settings.executable(name) for name in ("ffmpeg", "ffprobe")}
    if not all(engines.values()):
        pytest.skip("FFmpeg and ffprobe are needed to verify MP4 files.")
    data = (Path(__file__).parent / "fixtures/spoken/briefing.mp4").read_bytes()
    post = video_urls.video_post("https://www.facebook.com/reel/42/")
    transport = download_http.DownloadHTTP(300_000, site=post.site)
    attempted = []

    def reply(req, **kwargs):
        attempted.append(req.full_url)
        result = addinfourl(
            BytesIO(data if req.full_url.endswith("sd.mp4") else b"bad file"),
            Message(),
            req.full_url,
            200,
        )
        result.reason = "ok"
        return result

    monkeypatch.setattr(transport._opener, "open", reply)
    formats = [
        {"url": "https://video.example.fbcdn.net/" + path}
        for path in ("hd.mp4", "sd.mp4")
    ]
    output = tmp_path / "verified.mp4"
    properties = video_download._save_direct(
        post,
        {"id": post.id, "duration": 14},
        formats,
        transport,
        output,
        WorkerContext(engines, {}, 1_000_000, 200_000, max_download_bytes=300_000),
    )
    assert attempted == [f["url"] for f in formats]
    assert properties["audio_codec"] == "aac" and properties["video_codec"] == "h264"
    assert output.read_bytes() == data
