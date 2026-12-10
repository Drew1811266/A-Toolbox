"""Pilot native video exports explicitly offered on a public Reel or Pin."""

from html.parser import HTMLParser
from urllib.parse import urlsplit

from yt_dlp.extractor.facebook import FacebookIE, FacebookReelIE
from yt_dlp.extractor.pinterest import PinterestIE
from yt_dlp.networking.exceptions import HTTPError

from a_toolbox.contracts import ToolError
from a_toolbox.video_urls import video_post

from .video_download import (
    _incompatible,
    _media_url,
    _network_failure,
    _number,
    _restricted,
    _unavailable,
)


class _DownloadLinks(HTMLParser):
    def __init__(self, site):
        super().__init__()
        self.site = site
        self.urls = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            attributes = dict(attrs)
            url = attributes.get("href")
            if "download" in attributes and _media_url(url, site=self.site):
                self.urls.add(url)


def _offered(post, session):
    try:
        with session.urlopen(post.url) as page:
            try:
                current = video_post(page.url)
            except ToolError:
                raise _restricted() from None
            if current != post:
                raise _unavailable()
            links = _DownloadLinks(post.site)
            links.feed(page.read().decode("utf-8", errors="replace"))
            links.close()
            return links.urls
    except HTTPError as exc:
        exc.response.close()
        if exc.status in (404, 410):
            raise _unavailable() from None
        if exc.status in (401, 403):
            raise _restricted() from None
        raise _network_failure() from None


def _pin(post, session):
    return (
        PinterestIE(session)
        ._call_api(
            "Pin", post.id, {"field_set_key": "unauth_react_main_pin", "id": post.id}
        )
        .get("data")
    )


def _pinterest(post, session):
    pin = _pin(post, session)
    if not isinstance(pin, dict) or pin.get("id") != post.id:
        raise _unavailable()
    if (
        pin.get("privacy") != "public"
        or (pin.get("board") or {}).get("privacy") != "public"
    ):
        raise _restricted()
    if pin.get("is_native") is not True or (pin.get("embed") or {}).get("src"):
        raise _incompatible()
    video = pin.get("videos") or {}
    if story := pin.get("story_pin_data"):
        pages = story.get("pages") or []
        if len(pages) != 1:
            raise _incompatible()
        blocks = [b["video"] for b in pages[0].get("blocks", ()) if b.get("video")]
        if len(blocks) != 1:
            raise _incompatible()
        video = blocks[0]
    files = []
    for variant in (video.get("video_list") or {}).values():
        if not isinstance(variant, dict):
            continue
        url = variant.get("url")
        width, height = _number(variant.get("width")), _number(variant.get("height"))
        if (
            _media_url(url, site=post.site)
            and urlsplit(url).path.lower().endswith(".mp4")
            and 0 < width < height
            and abs(16 * width - 9 * height) <= 16
        ):
            files.append(
                {**variant, "duration": _number(variant.get("duration")) / 1000}
            )
    if not files:
        raise _incompatible()
    return {"id": post.id, "formats": files}


def _reel(post, session):
    forward = FacebookReelIE(session).extract(post.url)
    watch = f"https://m.facebook.com/watch/?v={post.id}&_rdr"
    if (
        forward.get("id") != post.id
        or forward.get("url") != watch
        or forward.get("ie_key") != FacebookIE.ie_key()
    ):
        raise _unavailable()
    return FacebookIE(session).extract(watch)


def extract(post, session):
    # The download attribute identifies the offered export. The same native
    # media URL must also belong to the requested post. A bookmark, image
    # permission flag, embed URL or playback rendition alone cannot qualify.
    offered = _offered(post, session)
    if not offered:
        raise _restricted()
    info = (
        _pinterest(post, session) if post.site == "pinterest" else _reel(post, session)
    )
    if not isinstance(info, dict) or info.get("id") != post.id:
        raise _unavailable()
    if (
        info.get("_type", "video") != "video"
        or info.get("has_drm")
        or info.get("live_status") not in (None, "not_live", "was_live")
        or info.get("is_live")
    ):
        raise _incompatible()
    if (
        info.get("availability") not in (None, "public")
        or _number(info.get("age_limit")) >= 18
    ):
        raise _restricted()
    files = [
        f
        for f in info.get("formats", ())
        if isinstance(f, dict) and f.get("url") in offered
    ]
    if not files:
        raise _restricted()
    duration = _number(info.get("duration") or files[0].get("duration"))
    if not duration or any(
        abs(_number(f.get("duration") or duration) - duration) > 1 for f in files
    ):
        raise _incompatible()
    files.sort(
        key=lambda f: (_number(f.get("height")), _number(f.get("width"))), reverse=True
    )
    return {**info, "duration": duration}, files
