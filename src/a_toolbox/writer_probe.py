"""Qualify a Writer installation with tiny native packages in private worker trees."""

import asyncio
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from .contracts import Product, ToolError
from .routes import WRITER_FILTERS
from .worker import supervise

MARKER = "A-Toolbox filter check"
CONTENT = {"docx": "word/document.xml", "odt": "content.xml"}
ROOT_TAG = {
    "docx": "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document",
    "odt": "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}document-content",
}
NAMESPACES = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
}


def write_sample(path, fmt):
    with ZipFile(path, "w") as package:
        if fmt == "docx":
            package.writestr(
                "[Content_Types].xml",
                """
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""",
            )
            package.writestr(
                "_rels/.rels",
                """
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""",
            )
            package.writestr(
                CONTENT[fmt],
                f"""
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>{MARKER}</w:t></w:r></w:p></w:body></w:document>""",
            )
        else:
            package.writestr("mimetype", "application/vnd.oasis.opendocument.text")
            package.writestr(
                "META-INF/manifest.xml",
                """
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">
<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>""",
            )
            package.writestr(
                CONTENT[fmt],
                f"""
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">
<office:body><office:text><text:p>{MARKER}</text:p></office:text></office:body></office:document-content>""",
            )


def try_filters(operation, source, output, arguments, context):
    """Worker entry point. Only an internally constructed qualification fixture reaches it."""
    source_format, target = source.suffix[1:], output.suffix[1:]
    exe = context.engines["soffice"]
    subprocess.run(
        [
            exe,
            "-env:UserInstallation=" + Path(context.writer_profile).as_uri(),
            "--headless",
            "--nologo",
            "--norestore",
            "--nodefault",
            "--nofirststartwizard",
            "--infilter=" + WRITER_FILTERS[source_format],
            "--convert-to",
            f"{target}:{WRITER_FILTERS[target]}",
            "--outdir",
            str(output.parent),
            str(source),
        ],
        check=True,
        cwd=Path(exe).parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={**os.environ, "SAL_DISABLESKIA": "1", "SAL_USE_VCLPLUGIN": "svp"},
    )
    try:
        with ZipFile(output) as package:
            verified = sum(
                member.file_size for member in package.infolist()
            ) <= context.max_output_bytes and matches_sample(package, target)
    except (OSError, ValueError, KeyError, BadZipFile, ElementTree.ParseError):
        verified = False
    if not verified:
        raise ToolError(
            "invalid_output",
            "Writer did not produce the expected filter-check document.",
        )
    return Product({}, "LibreOffice", "probe")


def matches_sample(package, target):
    root = ElementTree.fromstring(package.read(CONTENT[target]))
    if root.tag != ROOT_TAG[target]:
        return False
    if target == "odt":
        if package.read("mimetype") != b"application/vnd.oasis.opendocument.text":
            return False
        paragraphs = root.findall("office:body/office:text/text:p", NAMESPACES)
        return any("".join(p.itertext()) == MARKER for p in paragraphs)
    types = ElementTree.fromstring(package.read("[Content_Types].xml"))
    overrides = types.findall("ct:Override[@PartName='/word/document.xml']", NAMESPACES)
    if types.tag != "{" + NAMESPACES["ct"] + "}Types" or [
        o.get("ContentType") for o in overrides
    ] != [
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    ]:
        return False
    paragraphs = root.findall("w:body/w:p", NAMESPACES)
    return any(
        "".join(t.text or "" for t in p.findall(".//w:t", NAMESPACES)) == MARKER
        for p in paragraphs
    )


async def _trial(executable, temp, fmt, target):
    folder = temp / (fmt + "-" + target)
    outdir = folder / "out"
    outdir.mkdir(parents=True)
    source = folder / ("sample." + fmt)
    write_sample(source, fmt)
    output = outdir / ("sample." + target)
    limit = 1024 * 1024
    payload = {
        "handler": "a_toolbox.writer_probe:try_filters",
        "operation": "probe",
        "source": str(source),
        "output": str(output),
        "arguments": {},
        "context": {
            "engines": {"soffice": str(executable)},
            "versions": {},
            "max_pixels": 1,
            "max_output_bytes": limit,
            "writer_profile": str(folder / "profile"),
        },
    }
    try:
        await supervise(payload, folder, 30, limit)
    except (ToolError, OSError, subprocess.SubprocessError):
        return set()
    return {
        f"writer.import.{WRITER_FILTERS[fmt]}",
        f"writer.export.{WRITER_FILTERS[target]}",
    }


async def _trials(executable, temp, directions):
    results = await asyncio.gather(
        *(_trial(executable, temp, fmt, target) for fmt, target in directions)
    )
    return set().union(*results)


def qualify(executable, directions):
    # Registry construction is synchronous, including for hosts that already run an event loop.
    with (
        TemporaryDirectory(prefix="at-filter-") as temp,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        return pool.submit(
            asyncio.run, _trials(executable, Path(temp).resolve(), directions)
        ).result()
