"""Resolve document references inside their ZIP package before invoking Writer."""

import posixpath
import shutil
from copy import copy
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZipFile

from defusedxml import minidom

from a_toolbox.contracts import ToolError

XML_NS = "http://www.w3.org/XML/1998/namespace"
XML_BASE = "{" + XML_NS + "}base"


def external_content():
    return ToolError(
        "external_content",
        "This export accepts self-contained documents.",
        "Embed linked assets and remove macros, external fields and embedded executable objects.",
    )


def source_part(name):
    # An OPC relationship is relative to the source part, e.g. word/document.xml.
    directory, filename = posixpath.split(name)
    if posixpath.basename(directory) == "_rels" and filename.endswith(".rels"):
        return posixpath.join(posixpath.dirname(directory), filename[:-5])
    return name


def package_path(base, reference, *, absolute=False):
    uri = urlsplit(reference)
    path = unquote(uri.path)
    if (
        uri.scheme
        or uri.netloc
        or uri.query
        or reference.startswith("//")
        or urlsplit(path).scheme
        or path.startswith("//")
        or "\\" in path
        or any(ord(c) < 32 for c in path)
        or (path.startswith("/") and not absolute)
    ):
        raise external_content()
    if not path:
        return base
    parent = "" if path.startswith("/") else posixpath.dirname(base)
    resolved = posixpath.normpath(posixpath.join(parent, path.lstrip("/")))
    if resolved == ".." or resolved.startswith("../"):
        raise external_content()
    if resolved == ".":
        return ""
    if path.rsplit("/", 1)[-1] in {"", ".", ".."}:
        return resolved + "/"
    return resolved


def scoped_nodes(root, part):
    stack = [(root, part)]
    while stack:
        node, base = stack.pop()
        if node.get(XML_BASE):
            base = package_path(base, node.get(XML_BASE))
        yield node, base
        stack.extend((child, base) for child in reversed(node))


def checked_reference(part, base, key, value, names, editable, relationships_part):
    if not value:
        return value
    local = package_path(base, value, absolute=key == "Target")
    if key == "Target" and not relationships_part:
        # Custom XML can use Target as a data label. Only an OPC relationship
        # supplies a Target part for Writer to load.
        if value.startswith("/") and local not in names:
            raise external_content()
        return value
    # A fragment in the current part (or its current-directory base) is internal.
    if value.startswith("#") and (
        base == part or base.rstrip("/") == posixpath.dirname(part)
    ):
        return value
    if local not in names:
        if key in {"href", "src"}:
            if not local or not any(
                n.startswith(local.rstrip("/") + "/") for n in names
            ):
                raise external_content()
        elif value.startswith("/") or editable or base != part:
            raise ToolError(
                "invalid_file",
                "A document relationship refers to a missing package part.",
            )
    if base == part:
        return value
    # Writer builds can ignore xml:base on picture URIs and OPC relationships.
    # Render a private copy only if removing the base actually changes the target.
    try:
        ordinary = package_path(part, value, absolute=key == "Target")
    except ToolError:
        ordinary = None
    if ordinary == local:
        return value
    relative = posixpath.relpath(local, posixpath.dirname(part) or ".")
    if local.endswith("/"):
        relative += "/"
    fragment = urlsplit(value).fragment
    return quote(relative, safe="/") + ("#" + fragment if fragment else "")


def write_working_package(archive, path, changes, limit):
    """Retain entry order and XML namespace declarations, including prefixes used in values."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "x") as checked:
        for entry in archive.infolist():
            updates = changes.get(entry.filename)
            if updates is None:
                limit -= entry.file_size
                if limit < 0:
                    raise ToolError(
                        "size_limit",
                        "The expanded working document exceeds the package limit.",
                    )
                with (
                    archive.open(entry) as source,
                    checked.open(copy(entry), "w") as dest,
                ):
                    shutil.copyfileobj(source, dest, 64 * 1024)
                continue
            with minidom.parseString(archive.read(entry), forbid_dtd=True) as tree:
                for index, element in enumerate(tree.getElementsByTagName("*")):
                    if element.hasAttributeNS(XML_NS, "base"):
                        element.removeAttributeNS(XML_NS, "base")
                    for attr, value in updates.get(index, ()):
                        if attr.startswith("{"):
                            ns, name = attr[1:].split("}", 1)
                            element.getAttributeNodeNS(ns, name).value = value
                        else:
                            element.setAttribute(attr, value)
                xml = tree.toxml(encoding="utf-8")
            limit -= len(xml)
            if limit < 0:
                raise ToolError(
                    "size_limit",
                    "The expanded working document exceeds the package limit.",
                )
            checked.writestr(copy(entry), xml)
