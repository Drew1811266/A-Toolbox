import shutil
import subprocess
from pathlib import Path

import pytest

from a_toolbox.contracts import ToolError, WorkerContext
from a_toolbox.video_urls import video_post

pytest.importorskip("yt_dlp")
pytest.importorskip("yt_dlp_ejs")
from a_toolbox.providers import bilibili_download as bili
from a_toolbox.providers import video_download

POST = video_post("https://www.bilibili.com/video/BV1Yb411g7VV/")
VIEW = {
    "bvid": POST.id,
    "state": 0,
    "videos": 1,
    "cid": 42,
    "duration": 14,
    "rights": {"download": 1},
    "pages": [{"page": 1, "cid": 42, "from": "vupload", "duration": 14}],
}


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"bvid": "another"}, "source_unavailable"),
        ({"state": -1}, "source_restricted"),
        ({"rights": {}}, "source_restricted"),
        ({"rights": {"download": 0}}, "source_restricted"),
        ({"rights": {"download": 1, "ugc_pay_preview": 1}}, "source_restricted"),
        ({"is_upower_exclusive": True}, "source_restricted"),
        ({"videos": 2}, "unsupported_format"),
        ({"pages": [{"page": 1, "cid": 43, "from": "vupload"}]}, "unsupported_format"),
        ({"rights": {"download": 1, "is_stein_gate": 1}}, "unsupported_format"),
    ],
)
def test_public_post_requires_the_requested_native_single_part(change, code):
    with pytest.raises(ToolError) as error:
        bili.public_duration(POST, {"code": 0, "data": {**VIEW, **change}})
    assert error.value.code == code


def test_split_stream_budgets_preserve_sound_and_prefer_the_best_feasible_picture():
    base = {
        "url": "https://sample.bilivideo.com/picture",
        "ext": "mp4",
        "vcodec": "avc1",
        "width": 200,
        "height": 100,
        "filesize": 100,
        "acodec": "none",
    }
    bigger = {**base, "width": 800, "height": 400, "filesize": 600}
    sound = {
        "ext": "m4a",
        "url": "https://sample.bilivideo.com/sound",
        "vcodec": "none",
        "acodec": "mp4a.40.2",
        "filesize": 30,
    }
    info = {"duration": 3, "formats": [base, bigger, sound]}
    assert bili._select(info, 400_000, 360, 5000) == (base, sound)
    assert bili._select(info, 400_000, 3000, 150) == (base, sound)
    with pytest.raises(ToolError) as failure:
        bili._select(info, 400_000, 230, 5000)
    assert failure.value.code == "size_limit"
    with pytest.raises(ToolError) as failure:
        bili._select({**info, "formats": [base]}, 400_000, 1000, 5000)
    assert failure.value.code == "unsupported_format"
    assert bili._select(
        {**info, "has_audio": False, "formats": [base]}, 400_000, 1000, 5000
    ) == (base, None)


def test_format_selection_measures_each_track_once(monkeypatch):
    base = {
        "url": "https://a.bilivideo.com/mock",
        "ext": "mp4",
        "vcodec": "avc1",
        "acodec": "none",
        "width": 320,
        "height": 240,
    }
    audio = {**base, "ext": "m4a", "acodec": "aac", "vcodec": "none"}
    formats = [{**base, "tbr": x + 10} for x in range(64)]
    formats.extend({**audio, "tbr": x + 10} for x in range(64))
    measure = bili._estimate
    calls = []

    def record(fmt, seconds):
        calls.append(fmt)
        return measure(fmt, seconds)

    monkeypatch.setattr(bili, "_estimate", record)
    picture, sound = bili._select(
        {"formats": formats, "duration": 1}, 100_000, 1_000_000, 1_000_000
    )
    assert picture["tbr"] == sound["tbr"] == 73
    assert len(calls) == len(formats)


@pytest.mark.parametrize(
    ("player", "code"),
    [
        ({"timelength": 3000}, "source_restricted"),
        ({"timelength": 14000, "is_preview": True}, "source_restricted"),
        (
            {"timelength": 14000, "cur_production_type": 1, "dash": {"video": [{}]}},
            "unsupported_format",
        ),
        (
            {
                "timelength": 14000,
                "dash": {"video": [{}], "audio": [{"language": "en"}]},
            },
            "unsupported_format",
        ),
    ],
)
def test_requested_bv_and_part_gate_previews_and_alternate_audio(
    player, code, monkeypatch
):
    calls = []

    def api(self, url, post_id, *, query, **kw):
        assert post_id == POST.id and query["bvid"] == POST.id
        calls.append(url)
        if url.endswith("/view"):
            return {"code": 0, "data": VIEW}
        assert query["cid"] == VIEW["cid"] and kw["headers"]["Referer"] == POST.url
        return {"code": 0, "data": player}

    monkeypatch.setattr(bili.BiliBiliIE, "_download_json", api)
    with pytest.raises(ToolError) as error:
        bili._metadata(POST, None)
    assert error.value.code == code
    assert calls == [bili.API + "web-interface/view", bili.API + "player/playurl"]


def test_both_tracks_keep_their_original_presentation_times(
    settings, tmp_path, monkeypatch
):
    engines = {k: settings.executable(k) for k in ("ffmpeg", "ffprobe")}
    if not all(engines.values()):
        pytest.skip("The split-track check uses FFmpeg and ffprobe")
    context = WorkerContext(
        engines, {}, 1_000_000, 1_000_000, max_download_bytes=1_000_000
    )
    original = Path(__file__).parent / "fixtures/spoken/briefing.mp4"
    clips = {}
    for role, selector in (("picture", "0:v:0"), ("sound", "0:a:0")):
        clips[role] = tmp_path / (role + ".mp4")
        subprocess.run(
            [
                engines["ffmpeg"],
                "-v",
                "error",
                "-copyts",
                "-i",
                original,
                "-map",
                selector,
                "-c",
                "copy",
                "-use_editlist",
                "1",
                "-avoid_negative_ts",
                "disabled",
                clips[role],
            ],
            check=True,
        )
    video = {
        "url": "https://test.bilivideo.com/picture",
        "ext": "mp4",
        "width": 240,
        "height": 136,
        "vcodec": "avc1.42",
        "acodec": "none",
        "tbr": 80,
    }
    audio = {
        "url": "https://test.bilivideo.com/sound",
        "ext": "m4a",
        "vcodec": "none",
        "acodec": "mp4a.40.2",
        "tbr": 32,
    }
    info = {"id": POST.id, "duration": 14, "formats": [video, audio]}
    monkeypatch.setattr(bili, "_metadata", lambda post, session: info)

    class Transport:
        remaining_bytes = 1_000_000

    transport = Transport()

    def copy(transport, fmt, output, limit, *, referer):
        assert referer == POST.url
        path = clips[fmt["url"].rsplit("/", 1)[1]]
        assert path.stat().st_size <= min(transport.remaining_bytes, limit)
        transport.remaining_bytes -= path.stat().st_size
        with path.open("rb") as stream:
            shutil.copyfileobj(stream, output)

    target = tmp_path / "result.mp4"
    actual, fmt = bili.download(POST, None, transport, target, context, copy)
    assert video_download._verify(target, actual, fmt, context)["audio_codec"] == "aac"

    def packets(path, selector):
        return subprocess.check_output(
            [
                engines["ffprobe"],
                "-v",
                "error",
                "-select_streams",
                selector,
                "-show_packets",
                "-show_data_hash",
                "sha256",
                "-show_entries",
                "packet=pts_time,dts_time,data_hash",
                "-of",
                "csv",
                path,
            ]
        )

    for selector in ("v:0", "a:0"):
        assert packets(original, selector) == packets(target, selector)
    assert set(tmp_path.iterdir()) == {target, *clips.values()}
