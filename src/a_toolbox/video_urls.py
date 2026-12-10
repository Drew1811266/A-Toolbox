"""Identify individual video posts before starting a job or opening a connection."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from .contracts import ToolError

MAX_URL_LENGTH = 2048
URL_HINT = "Supply an HTTPS link to one supported public video post."
SITE_NAMES = {
    "youtube": "YouTube",
    "facebook": "Facebook Reels",
    "pinterest": "Pinterest",
    "bilibili": "Bilibili",
}
# Promote a pilot after its installed-package transfer and handoff pass.
QUALIFIED_SITES = frozenset({"youtube", "bilibili"})
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
# Sharing and playback parameters are discarded. Collection and redirect
# parameters are deliberately outside this set.
_SHARE_PARAMETERS = {
    "ab_channel",
    "app",
    "end",
    "feature",
    "pp",
    "si",
    "start",
    "t",
    "time_continue",
}
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")


@dataclass(frozen=True)
class VideoPost:
    site: str
    id: str
    url: str


def _parts(value):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= MAX_URL_LENGTH
        or not value.isprintable()
        or any(char.isspace() for char in value)
        or "\\" in value
        or _BAD_ESCAPE.search(value)
    ):
        raise ToolError("invalid_arguments", URL_HINT)
    try:
        parts = urlsplit(value)
        query = parse_qsl(
            parts.query, keep_blank_values=True, strict_parsing=True, errors="strict"
        )
    except ValueError:
        raise ToolError("invalid_arguments", URL_HINT) from None

    if parts.scheme != "https" or any(not item.isprintable() for _, item in query):
        raise ToolError("invalid_arguments", URL_HINT)
    return parts, query


def _youtube(parts, query):
    host = parts.netloc.lower()
    if host not in _YOUTUBE_HOSTS and host != "youtu.be":
        raise ToolError("invalid_arguments", URL_HINT)
    if parts.fragment and not re.fullmatch(r"t=[0-9hms]+", parts.fragment):
        raise ToolError("invalid_arguments", URL_HINT)

    ids = []
    for key, item in query:
        if key == "v":
            ids.append(item)
        elif key not in _SHARE_PARAMETERS and not re.fullmatch(r"utm_[a-z0-9_]+", key):
            raise ToolError("invalid_arguments", URL_HINT)
    if host == "youtu.be" and not ids:
        video_id = parts.path.removeprefix("/")
    elif host in _YOUTUBE_HOSTS and parts.path == "/watch" and len(ids) == 1:
        video_id = ids[0]
    elif host in _YOUTUBE_HOSTS and parts.path.startswith("/shorts/") and not ids:
        video_id = parts.path.removeprefix("/shorts/")
    else:
        raise ToolError("invalid_arguments", URL_HINT)
    if not _VIDEO_ID.fullmatch(video_id):
        raise ToolError("invalid_arguments", URL_HINT)
    return VideoPost("youtube", video_id, "https://www.youtube.com/watch?v=" + video_id)


def youtube_url(value: str) -> str:
    """Return the canonical watch URL for an individual YouTube video."""
    return _youtube(*_parts(value)).url


def video_post(value: str) -> VideoPost:
    parts, query = _parts(value)
    # Match the complete authority. Only the path identity goes into the
    # canonical URL or output filename. Sharing parameters never reach a site.
    host = parts.netloc.lower()
    if host in _YOUTUBE_HOSTS or host == "youtu.be":
        return _youtube(parts, query)
    if host in ("www.facebook.com", "m.facebook.com", "facebook.com"):
        site, prefix = "facebook", "https://www.facebook.com/reel/"
        match = re.fullmatch(r"/reel/([1-9][0-9]{0,19})/?", parts.path)
        share = {"mibextid", "fs"}
    elif host in ("www.pinterest.com", "pinterest.com"):
        site, prefix = "pinterest", "https://www.pinterest.com/pin/"
        match = re.fullmatch(
            r"/pin/(?:[a-zA-Z0-9_-]+--)?([1-9][0-9]{0,19})/?", parts.path
        )
        share = {"sender", "invite_code"}
    elif host in ("www.bilibili.com", "bilibili.com", "m.bilibili.com"):
        site, prefix = "bilibili", "https://www.bilibili.com/video/"
        match = re.fullmatch(r"/video/(BV1[a-zA-Z0-9]{9})/?", parts.path)
        share = {
            "spm_id_from",
            "vd_source",
            "share_source",
            "share_medium",
            "share_from",
            "t",
        }
    else:
        raise ToolError("invalid_arguments", URL_HINT)
    if (
        not match
        or parts.fragment
        or any(
            key not in share and not re.fullmatch(r"utm_[a-z0-9_]+", key)
            for key, _ in query
        )
    ):
        raise ToolError("invalid_arguments", URL_HINT)
    return VideoPost(site, match[1], prefix + match[1] + "/")
