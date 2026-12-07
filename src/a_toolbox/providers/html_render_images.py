"""Check that image resources the browser paints can be sampled as stills."""

import base64
import binascii
import re
from io import BytesIO
from urllib.parse import unquote_to_bytes
from xml.etree import ElementTree

from a_toolbox.contracts import ToolError

CSS_URL = re.compile(
    r"""\burl\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*?))\s*\)""", re.IGNORECASE
)


def invalid_image():
    return ToolError("invalid_file", "An image used by the scene could not be decoded.")


def unsupported_image():
    return ToolError(
        "unsupported_format",
        "Use still PNG, JPEG, WebP or self-contained SVG images in the scene.",
    )


def embedded_image(url):
    header, separator, encoded = url[5:].partition(",")
    if not separator:
        raise invalid_image()
    fields = header.lower().split(";")
    data = unquote_to_bytes(encoded)
    if fields[-1] == "base64":
        try:
            data = base64.b64decode(data)
        except (binascii.Error, ValueError) as exc:
            raise invalid_image() from exc
    return fields[0], BytesIO(data)


def check_svg(stream):
    try:
        root = ElementTree.parse(stream).getroot()
    except (ElementTree.ParseError, ValueError, LookupError) as exc:
        raise invalid_image() from exc
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise invalid_image()
    embedded = set()
    for node in root.iter():
        name = node.tag.rsplit("}", 1)[-1].lower()
        if name in (
            "animate",
            "animatemotion",
            "animatetransform",
            "set",
            "discard",
            "script",
            "audio",
            "video",
        ):
            raise unsupported_image()
        # The browser disables external resources when displaying an SVG as an image.
        # Internal fragments (gradient fills, masks, symbol uses) remain usable.
        references = []
        for key, value in node.attrib.items():
            if key.rsplit("}", 1)[-1] == "href" and name != "a":
                references.append(value)
        style = (node.text or "") if name == "style" else node.get("style", "")
        if re.search(r"@(?:-webkit-)?keyframes\b|@import\b", style, re.IGNORECASE):
            raise unsupported_image()
        for declaration in (*node.attrib.values(), style):
            for match in CSS_URL.finditer(declaration):
                references.append(match[1] or match[2] or match[3] or "")
        for reference in references:
            reference = reference.strip()
            if reference.lower().startswith("data:image/"):
                embedded.add(reference)
            elif not reference.startswith(
                ("#", "data:font/", "data:application/font-")
            ):
                raise unsupported_image()
    return embedded


def check_still_image(stream, media_type):
    if media_type == "image/svg+xml":
        return check_svg(stream)
    if media_type == "image/png":
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise invalid_image()
        # PNG requires the animation-control chunk to precede all pixel data.
        while len(chunk := stream.read(8)) == 8:
            kind = chunk[4:]
            if kind == b"acTL":
                raise unsupported_image()
            if kind == b"IDAT":
                return ()
            stream.seek(int.from_bytes(chunk[:4], "big") + 4, 1)
        raise invalid_image()
    if media_type == "image/webp":
        header = stream.read(21)
        if len(header) < 21 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            raise invalid_image()
        if header[12:16] == b"VP8X" and header[20] & 2:
            raise unsupported_image()
        return ()
    if media_type == "image/jpeg":
        if stream.read(3) != b"\xff\xd8\xff":
            raise invalid_image()
        return ()
    raise unsupported_image()
