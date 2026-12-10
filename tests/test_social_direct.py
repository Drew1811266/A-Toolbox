from io import BytesIO
from types import SimpleNamespace

import pytest

from a_toolbox.contracts import ToolError
from a_toolbox.video_urls import video_post

pytest.importorskip("yt_dlp")
pytest.importorskip("yt_dlp_ejs")
from a_toolbox.providers import social_direct

PIN = video_post("https://www.pinterest.com/pin/42/")
REEL = video_post("https://www.facebook.com/reel/42/")
FILE = "https://v1.pinimg.com/videos/example.mp4"


def page(post, markup):
    def open_page(url):
        assert url == post.url
        response = BytesIO(markup.encode())
        response.url = url
        return response

    return SimpleNamespace(urlopen=open_page)


def native_pin():
    return {
        "id": PIN.id,
        "privacy": "public",
        "is_native": True,
        "board": {"privacy": "public"},
        "is_eligible_for_image_download": True,
        "videos": {
            "video_list": {
                "V_720P": {"url": FILE, "width": 720, "height": 1280, "duration": 9750}
            }
        },
    }


@pytest.mark.parametrize(
    "markup",
    [
        '<video src="' + FILE + '"></video>',
        '<a href="' + FILE + '">Save to board</a>',
        '<a download href="https://v1.pinimg.com/another.mp4">Download</a>',
    ],
)
def test_playback_and_image_download_flags_do_not_grant_video_download(
    markup, monkeypatch
):
    monkeypatch.setattr(social_direct, "_pin", lambda post, session: native_pin())
    with pytest.raises(ToolError) as error:
        social_direct.extract(PIN, page(PIN, markup))
    assert error.value.code == "source_restricted"


def test_explicit_pin_export_keeps_the_exact_offered_file(monkeypatch):
    monkeypatch.setattr(social_direct, "_pin", lambda post, session: native_pin())
    info, formats = social_direct.extract(
        PIN, page(PIN, '<a href="' + FILE + '" download>Download</a>')
    )
    assert (info["id"], info["duration"]) == (PIN.id, 9.75)
    assert [f["url"] for f in formats] == [FILE]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"privacy": "secret"}, "source_restricted"),
        ({"id": "another"}, "source_unavailable"),
        ({"embed": {"src": "https://vimeo.com/42"}}, "unsupported_format"),
        ({"is_native": False}, "unsupported_format"),
        ({"story_pin_data": {"pages": [{}, {}]}}, "unsupported_format"),
    ],
)
def test_pins_bind_identity_and_decline_private_or_external_assets(
    changes, code, monkeypatch
):
    monkeypatch.setattr(
        social_direct, "_pin", lambda post, session: {**native_pin(), **changes}
    )
    with pytest.raises(ToolError) as error:
        social_direct.extract(PIN, page(PIN, '<a href="' + FILE + '" download></a>'))
    assert error.value.code == code


def test_reel_requires_an_explicit_export_before_requesting_video_metadata(monkeypatch):
    def never(*args):
        pytest.fail("A playback-only Reel cannot advance to media extraction")

    monkeypatch.setattr(social_direct, "_reel", never)
    with pytest.raises(ToolError) as error:
        social_direct.extract(
            REEL, page(REEL, '<video src="https://a.fbcdn.net/play.mp4"></video>')
        )
    assert error.value.code == "source_restricted"


def test_pin_with_no_download_action_stops_before_fetching_playback_metadata(
    monkeypatch,
):
    def never(*args):
        pytest.fail("A page without a native download offers no file to match")

    monkeypatch.setattr(social_direct, "_pin", never)
    with pytest.raises(ToolError) as error:
        social_direct.extract(PIN, page(PIN, "<video></video>"))
    assert error.value.code == "source_restricted"


@pytest.mark.parametrize(
    ("identity", "expected"), [("42", "ok"), ("43", "source_unavailable")]
)
def test_export_link_must_belong_to_the_requested_native_reel(
    identity, expected, monkeypatch
):
    media = "https://video.example.fbcdn.net/offer.mp4"
    monkeypatch.setattr(
        social_direct,
        "_reel",
        lambda post, session: {
            "id": identity,
            "formats": [
                {"url": media},
                {"url": "https://video.example.fbcdn.net/trailer.mp4"},
            ],
            "duration": 10,
        },
    )
    session = page(REEL, '<a download href="' + media + '">Download</a>')
    if expected == "ok":
        _, formats = social_direct.extract(REEL, session)
        assert [f["url"] for f in formats] == [media]
    else:
        with pytest.raises(ToolError) as error:
            social_direct.extract(REEL, session)
        assert error.value.code == expected
