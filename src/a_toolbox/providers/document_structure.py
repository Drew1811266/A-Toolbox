"""Compare the editable body of a checked Writer package across DOCX and ODT."""

import hashlib
import posixpath
from collections import Counter
from urllib.parse import unquote, urlsplit

from a_toolbox.contracts import ToolError
from a_toolbox.writer_probe import CONTENT, NAMESPACES, ROOT_TAG

W = "{" + NAMESPACES["w"] + "}"
CT = "{" + NAMESPACES["ct"] + "}"
OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
R = "{" + OFFICE_REL + "}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PIC = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
XLINK = "{http://www.w3.org/1999/xlink}"
OFFICE, TEXT, TABLE, STYLE, FO, DRAW, MANIFEST = (
    "{urn:oasis:names:tc:opendocument:xmlns:" + name + ":1.0}"
    for name in (
        "office",
        "text",
        "table",
        "style",
        "xsl-fo-compatible",
        "drawing",
        "manifest",
    )
)
DOCX_MAIN = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
ODT_MIME = "application/vnd.oasis.opendocument.text"
BODY_PARTS = {
    *CONTENT.values(),
    "word/styles.xml",
    "styles.xml",
    "META-INF/manifest.xml",
    "[Content_Types].xml",
    "word/_rels/document.xml.rels",
    "_rels/.rels",
}
ODF_PAGE_REGIONS = {
    STYLE + name
    for name in (
        "header",
        "footer",
        "header-left",
        "footer-left",
        "header-first",
        "footer-first",
    )
}


def unsupported(feature):
    return ToolError(
        "unsupported_format",
        f"The editable conversion does not support {feature}.",
        "Use a self-contained document with ordinary paragraphs, simple tables, embedded PNG/JPEG pictures and page breaks, or export to PDF.",
    )


def check_editable_element(node):
    if node.tag.startswith(W):
        tag = node.tag[len(W) :]
        if (
            tag in {"ins", "del", "delText", "cellIns", "cellDel", "cellMerge"}
            or tag.endswith("Change")
            or tag.startswith(
                (
                    "moveFrom",
                    "moveTo",
                    "customXmlInsRange",
                    "customXmlDelRange",
                    "customXmlMove",
                )
            )
        ):
            raise unsupported("unresolved tracked edits")
        if tag in {"fldSimple", "fldChar", "instrText", "delInstrText", "fldData"}:
            raise unsupported("dynamic fields")
        if tag in {
            "headerReference",
            "footerReference",
            "vMerge",
            "hMerge",
            "gridSpan",
        }:
            raise unsupported("headers, footers or merged table cells")
    elif node.tag in {
        TEXT + "changed-region",
        TEXT + "change",
        TEXT + "change-start",
        TEXT + "change-end",
    }:
        raise unsupported("unresolved tracked edits")
    elif node.tag in ODF_PAGE_REGIONS and len(node):
        raise unsupported("headers or footers")


def relationship_path(source_folder, target):
    path = unquote(urlsplit(target).path)
    return posixpath.normpath(posixpath.join(source_folder, path)).lstrip("/")


def style_breaks(parts, docx):
    """Record break properties by style family, including named and automatic styles."""
    styles = {"paragraph": {}, "table": {}}
    default = ""
    for name in ("word/styles.xml",) if docx else ("styles.xml", "content.xml"):
        root = parts.get(name)
        if root is None:
            continue
        if docx:
            for node in root.iter(W + "style"):
                if node.get(W + "type") != "paragraph":
                    continue
                key = node.get(W + "styleId")
                if node.get(W + "default") in {"1", "true", "on"}:
                    default = key
                parent = node.find(W + "basedOn")
                before = node.find(f"{W}pPr/{W}pageBreakBefore")
                styles["paragraph"][key] = (
                    parent.get(W + "val") if parent is not None else None,
                    word_switch(before),
                    None,
                )
        else:
            for node in root.iter():
                family = node.get(STYLE + "family")
                if (
                    node.tag not in {STYLE + "style", STYLE + "default-style"}
                    or family not in styles
                ):
                    continue
                key = node.get(STYLE + "name", "")
                props = node.find(STYLE + family + "-properties")
                values = {} if props is None else props.attrib
                before, after = (
                    values.get(FO + "break-" + side) for side in ("before", "after")
                )
                styles[family][key] = (
                    node.get(STYLE + "parent-style-name", "" if key else None),
                    before == "page" if before is not None else None,
                    after == "page" if after is not None else None,
                )
    return styles, default


def word_switch(element):
    if element is not None:
        return element.get(W + "val", "true") not in {"0", "false", "off"}
    return None


class Body:
    def __init__(self, archive, parts, fmt, limit):
        self.archive = archive
        self.docx = fmt == "docx"
        self.spaces_left = limit
        self.pictures = {}
        self.relationships = {}
        self.styles, self.default_style = style_breaks(parts, self.docx)
        self.resolved_styles = {"paragraph": {}, "table": {}}
        root = parts[CONTENT[fmt]]
        bodies = root.findall(W + "body" if self.docx else OFFICE + "body")
        if root.tag != ROOT_TAG[fmt] or len(bodies) != 1:
            raise ToolError(
                "invalid_file", "The package does not contain a Writer document body."
            )
        self.body = bodies[0]
        if self.docx:
            types = parts["[Content_Types].xml"]
            main = types.findall(f"{CT}Override[@PartName='/word/document.xml']")
            office = [
                r
                for r in parts["_rels/.rels"].findall(REL + "Relationship")
                if r.get("Type") == OFFICE_REL + "/officeDocument"
            ]
            if (
                types.tag != CT + "Types"
                or [r.get("ContentType") for r in main] != [DOCX_MAIN]
                or len(office) != 1
                or relationship_path("", office[0].get("Target", ""))
                != "word/document.xml"
            ):
                raise ToolError(
                    "invalid_file", "The package is not an editable DOCX document."
                )
            rels = parts.get("word/_rels/document.xml.rels")
            if rels is not None:
                for rel in rels.findall(REL + "Relationship"):
                    key = rel.get("Id")
                    if not key or key in self.relationships:
                        raise ToolError(
                            "invalid_file",
                            "The document has an ambiguous relationship.",
                        )
                    self.relationships[key] = rel
        else:
            if len(self.body) != 1 or self.body[0].tag != OFFICE + "text":
                raise ToolError(
                    "invalid_file", "The ODT body must contain a single text document."
                )
            self.body = self.body[0]
            manifest = parts["META-INF/manifest.xml"]
            roots = manifest.findall(f"{MANIFEST}file-entry[@{MANIFEST}full-path='/']")
            if manifest.tag != MANIFEST + "manifest" or [
                r.get(MANIFEST + "media-type") for r in roots
            ] != [ODT_MIME]:
                raise ToolError(
                    "invalid_file",
                    "The manifest does not declare an editable ODT document.",
                )

    def breaks(self, key, family="paragraph"):
        styles = self.styles[family]
        resolved = self.resolved_styles[family]
        trail = []
        seen = set()
        while key in styles and key not in resolved:
            if key in seen:
                raise ToolError("invalid_file", "The document contains a cyclic style.")
            seen.add(key)
            parent, before, after = styles[key]
            trail.append((key, before, after))
            key = parent
        before, after = resolved.get(key, (False, False))
        for name, local_before, local_after in reversed(trail):
            if local_before is not None:
                before = local_before
            if local_after is not None:
                after = local_after
            resolved[name] = before, after
        return before, after

    def picture(self, path):
        if path not in self.pictures:
            try:
                info = self.archive.getinfo(path)
            except KeyError as exc:
                raise ToolError(
                    "invalid_file", "The document refers to a missing picture."
                ) from exc
            if info.is_dir():
                raise ToolError("invalid_file", "The picture is not a package file.")
            with self.archive.open(path) as stream:
                header = stream.read(12)
                if not header.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
                    raise unsupported("this picture format")
                digest = hashlib.sha256(header)
                while block := stream.read(64 * 1024):
                    digest.update(block)
            self.pictures[path] = digest.hexdigest()
        return "picture", self.pictures[path]

    def word_inline(self, paragraph):
        for item in paragraph:
            tag = item.tag
            if tag == W + "r":
                yield from self.word_inline(item)
            elif tag == W + "t":
                yield "text", item.text or ""
            elif tag == W + "br":
                kind = item.get(W + "type", "textWrapping")
                if kind not in {"textWrapping", "page"}:
                    raise unsupported("column breaks")
                yield ("page", "") if kind == "page" else ("text", "\n")
            elif tag in {W + "tab", W + "cr", W + "noBreakHyphen", W + "softHyphen"}:
                yield (
                    "text",
                    {
                        W + "tab": "\t",
                        W + "cr": "\n",
                        W + "noBreakHyphen": "\u2011",
                        W + "softHyphen": "\u00ad",
                    }[tag],
                )
            elif tag == W + "drawing":
                pictures = item.findall(f".//{PIC}pic")
                blips = item.findall(f".//{DRAWING}blip")
                if len(pictures) != 1 or len(blips) != 1:
                    raise unsupported("drawings other than a single embedded picture")
                rel = self.relationships.get(blips[0].get(R + "embed"))
                if rel is None or rel.get("Type") != OFFICE_REL + "/image":
                    raise ToolError(
                        "invalid_file",
                        "The picture relationship is missing or invalid.",
                    )
                yield self.picture(relationship_path("word", rel.get("Target", "")))
            elif tag == W + "hyperlink":
                anchor = item.get(W + "anchor")
                if not anchor:
                    raise unsupported("links outside the document")
                yield "link", anchor
                yield from self.word_inline(item)
                yield "end-link", ""
            elif tag == W + "bookmarkStart":
                name = item.get(W + "name", "")
                if name != "_GoBack":
                    yield "bookmark", name
            elif tag not in {
                W + "pPr",
                W + "rPr",
                W + "proofErr",
                W + "bookmarkEnd",
                W + "lastRenderedPageBreak",
            }:
                raise unsupported(
                    "this paragraph content (" + tag.rsplit("}", 1)[-1] + ")"
                )

    def odf_inline(self, paragraph):
        if paragraph.text:
            yield "text", paragraph.text
        for item in paragraph:
            tag = item.tag
            if tag == TEXT + "span":
                yield from self.odf_inline(item)
            elif tag == TEXT + "s":
                count = int(item.get(TEXT + "c", 1))
                if not 0 < count <= self.spaces_left:
                    raise ToolError(
                        "size_limit",
                        "The expanded paragraph spacing exceeds the package limit.",
                    )
                self.spaces_left -= count
                yield "text", " " * count
            elif tag in {TEXT + "tab", TEXT + "line-break"}:
                yield "text", "\t" if tag == TEXT + "tab" else "\n"
            elif tag == DRAW + "frame":
                if len(item) != 1 or item[0].tag != DRAW + "image" or len(item[0]):
                    raise unsupported("frames other than a single embedded picture")
                yield self.picture(
                    relationship_path("", item[0].get(XLINK + "href", ""))
                )
            elif tag == TEXT + "a":
                href = unquote(item.get(XLINK + "href", ""))
                if not href.startswith("#"):
                    raise unsupported("links outside the document")
                yield "link", href[1:]
                yield from self.odf_inline(item)
                yield "end-link", ""
            elif tag in {TEXT + "bookmark", TEXT + "bookmark-start"}:
                name = item.get(TEXT + "name", "")
                if name != "_GoBack":
                    yield "bookmark", name
            elif tag not in {TEXT + "bookmark-end", TEXT + "soft-page-break"}:
                raise unsupported(
                    "this paragraph content or field (" + tag.rsplit("}", 1)[-1] + ")"
                )
            if item.tail:
                yield "text", item.tail

    def paragraph(self, node):
        if self.docx:
            style = node.find(f"{W}pPr/{W}pStyle")
            before, after = self.breaks(
                style.get(W + "val") if style is not None else self.default_style
            )
            override = word_switch(node.find(f"{W}pPr/{W}pageBreakBefore"))
            if override is not None:
                before = override
            if (
                node.find(f"{W}pPr/{W}sectPr") is not None
                or node.find(f"{W}pPr/{W}numPr") is not None
            ):
                raise unsupported("multiple sections or numbered lists")
            inline = self.word_inline(node)
        else:
            before, after = self.breaks(node.get(TEXT + "style-name", ""))
            inline = self.odf_inline(node)
        if before:
            yield "page", ""
        # Writer moves trailing run breaks onto the following paragraph's style
        # and can split a paragraph at a mid-run page break. Compare the same
        # editable paragraphs on either side, including real empty paragraphs.
        text = []
        ended_with_break = False
        for kind, value in inline:
            if kind == "text":
                if value:
                    text.append(value)
                    ended_with_break = False
                continue
            if text:
                yield "text", "".join(text)
                text.clear()
            ended_with_break = kind == "page"
            if ended_with_break:
                yield "paragraph", ""
            yield kind, value
        if text:
            yield "text", "".join(text)
        if not ended_with_break:
            yield "paragraph", ""
        if after:
            yield "page", ""

    def blocks(self, node):
        for item in node:
            tag = item.tag
            if tag in {W + "p", TEXT + "p", TEXT + "h"}:
                yield from self.paragraph(item)
            elif tag in TABLE_TAGS:
                if tag == TABLE + "table" and any(
                    self.breaks(item.get(TABLE + "style-name", ""), "table")
                ):
                    raise unsupported("page breaks applied to tables")
                if (
                    any(
                        item.get(TABLE + attr, "1") != "1"
                        for attr in (
                            "number-rows-repeated",
                            "number-columns-repeated",
                            "number-columns-spanned",
                            "number-rows-spanned",
                        )
                    )
                    or TABLE + "formula" in item.attrib
                ):
                    raise unsupported("merged, repeated or calculated table cells")
                kind = TABLE_TAGS[tag]
                yield kind, ""
                yield from self.blocks(item)
                yield "end-" + kind, ""
            elif tag == TABLE + "table-header-rows":
                yield from self.blocks(item)
            elif tag not in NON_BODY_CONTENT:
                raise unsupported(
                    "this document body element (" + tag.rsplit("}", 1)[-1] + ")"
                )


TABLE_TAGS = {
    W + "tbl": "table",
    TABLE + "table": "table",
    W + "tr": "row",
    TABLE + "table-row": "row",
    W + "tc": "cell",
    TABLE + "table-cell": "cell",
}
NON_BODY_CONTENT = {
    W + "sectPr",
    W + "tblPr",
    W + "tblGrid",
    W + "trPr",
    W + "tcPr",
    TABLE + "table-column",
    TEXT + "sequence-decls",
    TEXT + "tracked-changes",
    TEXT + "variable-decls",
    TEXT + "user-field-decls",
}


def signature(archive, parts, fmt, limit):
    body = Body(archive, parts, fmt, limit)
    digest = hashlib.sha256()
    counts = Counter()
    for kind, value in body.blocks(body.body):
        counts[kind] += 1
        data = value.encode("utf-8")
        digest.update(kind.encode("ascii") + b"\0" + len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.digest(), {
        "paragraph_count": counts["paragraph"],
        "table_count": counts["table"],
        "picture_count": counts["picture"],
        "page_break_count": counts["page"],
    }
