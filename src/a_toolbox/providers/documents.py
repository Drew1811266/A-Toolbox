"""Export self-contained office documents using a dedicated Writer profile."""

import os
import re
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from a_toolbox.contracts import Product, ToolError
from a_toolbox.routes import WRITER_FILTERS

from . import document_structure
from .document_paths import (
    checked_reference,
    external_content,
    scoped_nodes,
    source_part,
    write_working_package,
)


def check_package(source, max_expanded, *, editable=False, writer_input=None):
    try:
        with zipfile.ZipFile(source) as archive:
            files = archive.infolist()
            if len(files) > 10000 or sum(f.file_size for f in files) > max_expanded:
                raise ToolError(
                    "size_limit", "The expanded document exceeds the package limit."
                )
            names = {f.filename for f in files}
            if len(names) != len(files):
                raise ToolError(
                    "invalid_file", "The document contains duplicate package entries."
                )
            if source.suffix.lower() == ".docx":
                if not {"[Content_Types].xml", "word/document.xml"} <= names:
                    raise ToolError("invalid_file", "The input is not a DOCX document.")
            elif (
                "content.xml" not in names
                or "mimetype" not in names
                or archive.read("mimetype")
                != b"application/vnd.oasis.opendocument.text"
            ):
                raise ToolError("invalid_file", "The input is not an ODT document.")
            parts_for_comparison = {}
            changes = {}
            for entry in files:
                name = entry.filename.lower()
                if entry.flag_bits & 1:
                    raise ToolError(
                        "invalid_file", "Encrypted documents cannot be exported."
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
                if editable and entry.filename in document_structure.BODY_PARTS:
                    parts_for_comparison[entry.filename] = xml
                instructions = []
                part = source_part(entry.filename)
                for index, (node, base) in enumerate(scoped_nodes(xml, part)):
                    tag = node.tag.rsplit("}", 1)[-1]
                    if node.tag == document_structure.MANIFEST + "encryption-data":
                        raise ToolError(
                            "invalid_file", "Encrypted documents cannot be exported."
                        )
                    if node.get("TargetMode", "").lower() == "external":
                        raise external_content()
                    for attr, value in node.attrib.items():
                        key = attr.rsplit("}", 1)[-1]
                        if key in ("href", "src", "Target"):
                            checked = checked_reference(
                                part,
                                base,
                                key,
                                value,
                                names,
                                editable,
                                relationships_part=part != entry.filename,
                            )
                            if checked != value:
                                node.set(attr, checked)
                                if writer_input is not None:
                                    edits = changes.setdefault(entry.filename, {})
                                    edits.setdefault(index, []).append((attr, checked))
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
                    if editable:
                        document_structure.check_editable_element(node)
                if re.search(
                    r"\b(?:INCLUDEPICTURE|INCLUDETEXT|DDEAUTO|DDE|LINK|DATABASE)\b",
                    "".join(instructions),
                    re.IGNORECASE,
                ):
                    raise external_content()
            content = None
            if editable:
                content = document_structure.signature(
                    archive,
                    parts_for_comparison,
                    source.suffix.lower()[1:],
                    max_expanded,
                )
            if changes:
                write_working_package(archive, writer_input, changes, max_expanded)
            return content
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
    editable = operation == "document_convert"
    source_format = source.suffix.lower()[1:]
    target = arguments["target_format"] if editable else "pdf"
    if editable and (target not in WRITER_FILTERS or target == source_format):
        raise ToolError("invalid_arguments", "Select the other editable Writer format.")
    limit = min(256 * 1024 * 1024, context.max_output_bytes * 2)
    profile = Path(context.writer_profile)
    writer_input = profile / "input" / source.name
    original = check_package(
        source, limit, editable=editable, writer_input=writer_input
    )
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
        *(["--infilter=" + WRITER_FILTERS[source_format]] if editable else []),
        "--convert-to",
        f"{target}:{WRITER_FILTERS[target]}" if editable else "pdf:writer_pdf_Export",
        "--outdir",
        str(output.parent),
        str(writer_input if writer_input.is_file() else source),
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
    produced = output.parent / source.with_suffix("." + target).name
    if result.returncode or not produced.is_file():
        raise ToolError(
            "conversion_failed",
            f"LibreOffice did not produce a readable {target.upper()}.",
        )
    if editable:
        try:
            converted = check_package(produced, limit, editable=True)
        except ToolError as exc:
            if exc.code == "size_limit":
                raise
            raise ToolError(
                "invalid_output",
                "Writer produced an invalid or unsupported editable package.",
            ) from exc
        if converted != original:
            raise ToolError(
                "invalid_output",
                "The editable export changed paragraph, table, picture or page-break content.",
                "Simplify the document or export to PDF to keep its layout.",
            )
        produced.replace(output)
        return Product(
            {
                "source_format": source_format,
                "target_format": target,
                "profile": "writer-" + target,
                "filter": WRITER_FILTERS[target],
                **original[1],
            },
            "LibreOffice",
            context.versions["LibreOffice"],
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
