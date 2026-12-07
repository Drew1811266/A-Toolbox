"""Portable names for the local files an agent supplies with an HTML scene."""

import re
from pathlib import PurePosixPath

from .contracts import ToolError

ASSET_TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
_RESERVED = re.compile(
    r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])\Z", re.IGNORECASE
)
_FORBIDDEN = re.compile(r'[\x00-\x1f\x7f<>:"\\|?*#%]')


def validate_asset_names(names):
    if not isinstance(names, (tuple, list)) or len(names) > 64:
        raise ToolError("invalid_arguments", "Supply up to 64 local scene assets.")
    seen = set()
    for name in names:
        if (
            not isinstance(name, str)
            or not 1 <= len(name) <= 512
            or _FORBIDDEN.search(name)
        ):
            raise ToolError(
                "invalid_arguments", "Supply portable relative asset filenames."
            )
        parts = name.split("/")
        if any(
            not part
            or part.endswith((" ", "."))
            or _RESERVED.fullmatch(part.partition(".")[0].rstrip())
            for part in parts
        ):
            raise ToolError(
                "invalid_arguments", "Use filenames inside the HTML file's directory."
            )
        if PurePosixPath(name).suffix.lower() not in ASSET_TYPES:
            raise ToolError(
                "invalid_arguments",
                "Unsupported HTML asset type.",
                "Use CSS, JS, PNG, JPEG, WebP, SVG, WOFF or WOFF2.",
            )
        key = name.casefold()
        if key in seen:
            raise ToolError(
                "invalid_arguments", "Supply each HTML asset filename once."
            )
        seen.add(key)
