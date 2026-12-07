"""Normalize individual YouTube links before any workspace job or network request."""

import re
from urllib.parse import parse_qsl, urlsplit

from .contracts import ToolError

MAX_URL_LENGTH = 2048
URL_HINT = "Supply an HTTPS link to a single public YouTube video."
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


def youtube_url(value: str) -> str:
    """Return a fresh watch URL containing only a validated video ID."""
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

    # Checking the complete authority excludes credentials, ports, subdomains
    # outside the allowlist and trailing-dot spellings.
    host = parts.netloc.lower()
    if parts.scheme != "https" or (host not in _YOUTUBE_HOSTS and host != "youtu.be"):
        raise ToolError("invalid_arguments", URL_HINT)
    if parts.fragment and not re.fullmatch(r"t=[0-9hms]+", parts.fragment):
        raise ToolError("invalid_arguments", URL_HINT)

    ids = []
    for key, item in query:
        if not item.isprintable():
            raise ToolError("invalid_arguments", URL_HINT)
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
    return "https://www.youtube.com/watch?v=" + video_id
