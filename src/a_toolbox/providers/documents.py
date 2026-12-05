"""Render a self-contained office document using a dedicated Writer profile."""

import os
import re
import subprocess
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from a_toolbox.contracts import Product, ToolError


def external_content():
    return ToolError(
        "external_content",
        "This export accepts self-contained documents.",
        "Embed linked assets and remove macros, external fields and embedded executable objects.",
    )


def check_package(source, max_expanded):
    try:
        with zipfile.ZipFile(source) as archive:
            files = archive.infolist()
            if len(files) > 10000 or sum(f.file_size for f in files) > max_expanded:
                raise ToolError(
                    "size_limit", "The expanded document exceeds the package limit."
                )
            names = {f.filename for f in files}
            if source.suffix == ".docx":
                if not {"[Content_Types].xml", "word/document.xml"} <= names:
                    raise ToolError("invalid_file", "The input is not a DOCX document.")
            elif (
                "content.xml" not in names
                or "mimetype" not in names
                or archive.read("mimetype")
                != b"application/vnd.oasis.opendocument.text"
            ):
                raise ToolError("invalid_file", "The input is not an ODT document.")
            for entry in files:
                name = entry.filename.lower()
                if entry.flag_bits & 1:
                    raise ToolError(
                        "invalid_file", "Encrypted documents cannot be rendered."
                    )
                parts = PurePosixPath(name).parts
                if ".." in parts or name.startswith("/") or "\\" in name:
                    raise ToolError(
                        "invalid_file", "The document has an invalid internal path."
                    )
                if (
                    any(
                        part in {"basic", "scripts", "activex", "embeddings"}
                        for part in parts
                    )
                    or "vbaproject" in name
                ):
                    raise external_content()
                if not name.endswith((".xml", ".rels", ".svg", ".rdf")):
                    continue
                xml = ElementTree.fromstring(archive.read(entry), forbid_dtd=True)
                instructions = []
                for node in xml.iter():
                    tag = node.tag.rsplit("}", 1)[-1]
                    if node.get("TargetMode", "").lower() == "external":
                        raise external_content()
                    for attr, value in node.attrib.items():
                        key = attr.rsplit("}", 1)[-1]
                        if key in ("href", "src", "Target"):
                            target = unquote(value)
                            if (
                                urlsplit(target).scheme
                                or target.startswith(("//", "\\\\", "/"))
                                and not (
                                    key == "Target"
                                    and target.startswith("/")
                                    and target[1:] in names
                                )
                                or "\\" in target
                            ):
                                raise external_content()
                            # Relative ODF links must refer to packaged data, never a sibling on disk.
                            if (
                                key in ("href", "src")
                                and target
                                and not target.startswith("#")
                            ):
                                local = target.removeprefix("./").split("#")[0]
                                if local not in names and not any(
                                    n.startswith(local.rstrip("/") + "/") for n in names
                                ):
                                    raise external_content()
                        elif key == "instr":
                            instructions.append(value)
                    if tag in (
                        "script",
                        "event-listener",
                        "object-ole",
                        "dde-connection",
                        "externalData",
                    ):
                        raise external_content()
                    if tag == "instrText":
                        instructions.append(node.text or "")
                if re.search(
                    r"\b(?:INCLUDEPICTURE|INCLUDETEXT|DDEAUTO|DDE|LINK|DATABASE)\b",
                    "".join(instructions),
                    re.IGNORECASE,
                ):
                    raise external_content()
    except (
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        ElementTree.ParseError,
        DefusedXmlException,
        RuntimeError,
    ) as exc:
        raise ToolError(
            "invalid_file", "Cannot read the office document package."
        ) from exc


def run(operation, source, output, arguments, context):
    check_package(source, min(256 * 1024 * 1024, context.max_output_bytes * 2))
    profile = Path(context.writer_profile)
    user = profile / "user"
    user.mkdir(parents=True)
    user.joinpath("registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
        '<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>'
        '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>'
        '<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>'
        '<item oor:path="/org.openoffice.Office.Writer/Content/Update">'
        '<prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item></oor:items>',
        encoding="utf-8",
    )
    cmd = [
        context.engines["soffice"],
        "-env:UserInstallation=" + profile.as_uri(),
        "--headless",
        "--nologo",
        "--norestore",
        "--nofirststartwizard",
        "--nodefault",
        "--convert-to",
        "pdf:writer_pdf_Export",
        "--outdir",
        str(output.parent),
        str(source),
    ]
    try:
        result = subprocess.run(
            cmd,
            check=False,
            cwd=Path(cmd[0]).parent,
            env={**os.environ, "SAL_DISABLESKIA": "1", "SAL_USE_VCLPLUGIN": "svp"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError as exc:
        raise ToolError(
            "dependency_unavailable",
            "LibreOffice Writer is unavailable.",
            "Restore the configured installation.",
        ) from exc
    produced = output.parent / source.with_suffix(".pdf").name
    if result.returncode or not produced.is_file():
        raise ToolError(
            "conversion_failed", "LibreOffice did not produce a readable PDF."
        )
    produced.replace(output)
    try:
        with output.open("rb") as stream:
            pages = len(PdfReader(stream).pages)
        if not pages:
            raise ToolError("invalid_output", "Writer produced a PDF with no pages.")
    except (OSError, PdfReadError, ValueError) as exc:
        raise ToolError("invalid_output", "The rendered PDF cannot be opened.") from exc
    return Product(
        {"page_count": pages}, "LibreOffice", context.versions["LibreOffice"]
    )
