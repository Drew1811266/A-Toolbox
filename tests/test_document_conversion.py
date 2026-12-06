import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest
from conftest import invoke
from defusedxml import ElementTree
from PIL import Image, ImageChops, ImageFilter
from pypdf import PdfReader

from a_toolbox.contracts import ToolError


def copy_package(source, destination, changes=None, omit=()):
    with ZipFile(source) as original, ZipFile(destination, "w") as edited:
        for member in original.infolist():
            if member.filename in omit:
                continue
            data = original.read(member)
            for before, after in (changes or {}).get(member.filename, ()):
                assert before in data
                data = data.replace(before, after)
            edited.writestr(member, data)


def ink_pages(pdf, prefix):
    renderer = shutil.which("pdftoppm")
    if renderer is None:
        if os.getenv("ATOOLBOX_REQUIRE_ALL"):
            pytest.fail("Install pdftoppm for the Writer layout check.")
        pytest.skip("The optional pdftoppm renderer is unavailable.")
    subprocess.run(
        [renderer, "-r", "72", "-png", str(pdf), str(prefix)],
        check=True,
        timeout=30,
        capture_output=True,
    )
    result = []
    for page in (1, 2):
        with Image.open(prefix.with_name(f"{prefix.name}-{page}.png")) as image:
            result.append(image.convert("L").point(lambda v: 255 if v < 220 else 0))
    return result


@pytest.mark.parametrize(("first", "target"), [("docx", "odt"), ("odt", "docx")])
@pytest.mark.parametrize("cjk", [False, True], ids=["native", "cjk"])
def test_editable_packages_preserve_structure_and_render(service, first, target, cjk):
    workspace = service.workspace.root
    source = workspace / ("brief." + first)
    marker = "Second page marker"
    if cjk:
        marker += " 中文文件 かな 한글"
        # Both reference hosts have a local face that covers the Han, kana and Hangul samples.
        asian_font = b"Malgun Gothic" if os.name == "nt" else b"Noto Sans CJK KR"
        original = source
        source = workspace / ("CJK brief." + first)
        copy_package(
            original,
            source,
            {
                "word/document.xml": [(b"Second page marker", marker.encode())],
                "word/styles.xml": [
                    (
                        b'w:hAnsi="Liberation Sans"',
                        b'w:hAnsi="Liberation Sans" w:eastAsia="' + asian_font + b'"',
                    )
                ],
                "content.xml": [
                    (b"Second page marker", marker.encode()),
                    (
                        b'fo:break-before="page"',
                        b'fo:break-before="page" fo:line-height="18pt"',
                    ),
                ],
                "styles.xml": [
                    (
                        b'fo:font-family="Liberation Sans"',
                        b'fo:font-family="Liberation Sans" style:font-family-asian="'
                        + asian_font
                        + b'"',
                    )
                ],
            },
        )
    original_hash = hashlib.sha256(source.read_bytes()).digest()
    result = invoke(service, "document_convert", path=source.name, target_format=target)
    assert result["engine"] == {
        "name": "LibreOffice",
        "version": service.registry.versions["LibreOffice"],
    }
    properties = result["properties"]
    assert (properties["source_format"], properties["target_format"]) == (first, target)
    assert (
        properties["table_count"]
        == properties["picture_count"]
        == properties["page_break_count"]
        == 1
    )
    editable = workspace / result["output"]["path"]
    assert (
        editable.suffix == "." + target
        and editable.stat().st_size == result["output"]["bytes"]
    )
    with ZipFile(editable) as package:
        xml = ElementTree.fromstring(
            package.read("word/document.xml" if target == "docx" else "content.xml")
        )
        assert marker in ["".join(p.itertext()) for p in xml.findall(".//{*}p")]
        cells = xml.findall(".//{*}tc" if target == "docx" else ".//{*}table-cell")
        assert ["".join(cell.itertext()).strip() for cell in cells] == [
            "Asset",
            "Interview",
        ]
        pictures = [
            name
            for name in package.namelist()
            if name.startswith(("word/media/", "Pictures/")) and not name.endswith("/")
        ]
        assert len(pictures) == 1
        assert (
            hashlib.sha256(package.read(pictures[0])).hexdigest()
            == "51677bb48cda5320f184a031e5bd9a313ef36c06961b94dbe17da71fe8953dd5"
        )
    pdfs = []
    for path in (source, editable):
        exported = invoke(
            service, "document_to_pdf", path=path.relative_to(workspace).as_posix()
        )
        pdf = workspace / exported["output"]["path"]
        pdfs.append(pdf)
        pages = PdfReader(pdf).pages
        assert len(pages) == 2
        first_page = pages[0].extract_text()
        assert (
            first_page.index("A-Toolbox fixture brief")
            < first_page.index("Asset")
            < first_page.index("Interview")
        )
        assert len(pages[0].images) == 1 and marker in " ".join(
            pages[1].extract_text().split()
        )
    assert hashlib.sha256(source.read_bytes()).digest() == original_hash
    before, after = (
        ink_pages(pdf, workspace / prefix)
        for pdf, prefix in zip(pdfs, ("before", "after"))
    )
    for original, converted in zip(before, after, strict=True):
        assert original.size == converted.size
        for left, right in ((original, converted), (converted, original)):
            missing = ImageChops.subtract(left, right.filter(ImageFilter.MaxFilter(3)))
            assert missing.histogram()[255] < 0.06 * left.histogram()[255]


@pytest.mark.parametrize(
    ("first", "part", "before", "after", "code"),
    [
        (
            "docx",
            "word/document.xml",
            b"<w:r><w:t>Asset</w:t></w:r>",
            b'<w:ins w:id="1" w:author="Test"><w:r><w:t>Asset</w:t></w:r></w:ins>',
            "unsupported_format",
        ),
        (
            "docx",
            "word/document.xml",
            b"<w:r><w:t>Asset</w:t></w:r>",
            b'<w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>',
            "unsupported_format",
        ),
        (
            "docx",
            "word/document.xml",
            b"<w:t>Asset</w:t>",
            b'<w:fldChar w:fldCharType="begin"/><w:instrText>DATE</w:instrText><w:fldChar w:fldCharType="end"/>',
            "unsupported_format",
        ),
        (
            "odt",
            "content.xml",
            b"Second page marker",
            b'<text:change-start text:change-id="c1"/>Second page marker<text:change-end text:change-id="c1"/>',
            "unsupported_format",
        ),
        (
            "odt",
            "content.xml",
            b"Second page marker",
            b"<text:page-number>2</text:page-number>",
            "unsupported_format",
        ),
        (
            "odt",
            "META-INF/manifest.xml",
            b"</manifest:manifest>",
            b"<manifest:encryption-data/></manifest:manifest>",
            "invalid_file",
        ),
        (
            "docx",
            "word/document.xml",
            b'r:embed="rId9"',
            b'r:embed="absent"',
            "invalid_file",
        ),
        (
            "docx",
            "word/_rels/document.xml.rels",
            b'Target="media/image1.png"',
            b'TargetMode="External" Target="file:///linked-image.png"',
            "external_content",
        ),
        (
            "odt",
            "content.xml",
            b"Pictures/marker.png",
            b"file:///linked-image.png",
            "external_content",
        ),
        (
            "docx",
            "[Content_Types].xml",
            b"wordprocessingml.document.main+xml",
            b"wordprocessingml.template.main+xml",
            "invalid_file",
        ),
        ("odt", "content.xml", b"office:text", b"office:spreadsheet", "invalid_file"),
    ],
    ids=[
        "word-revision",
        "simple-field",
        "complex-field",
        "odf-revision",
        "odf-field",
        "encrypted",
        "missing-image-id",
        "word-link",
        "odf-link",
        "template",
        "spreadsheet",
    ],
)
def test_rejected_document_is_never_published(
    service, first, part, before, after, code
):
    workspace = service.workspace.root
    candidate = workspace / ("edited." + first)
    copy_package(workspace / ("brief." + first), candidate, {part: [(before, after)]})
    with pytest.raises(ToolError) as failure:
        invoke(
            service,
            "document_convert",
            path=candidate.name,
            target_format="odt" if first == "docx" else "docx",
        )
    assert failure.value.code == code
    assert not list((workspace / "exports").glob("[0-9a-f]*"))


@pytest.mark.parametrize(
    ("first", "picture"),
    [("docx", "word/media/image1.png"), ("odt", "Pictures/marker.png")],
)
def test_missing_picture_part_cannot_be_published(service, first, picture):
    workspace = service.workspace.root
    candidate = workspace / ("incomplete." + first)
    copy_package(workspace / ("brief." + first), candidate, omit=(picture,))
    with pytest.raises(ToolError) as failure:
        invoke(
            service,
            "document_convert",
            path=candidate.name,
            target_format="odt" if first == "docx" else "docx",
        )
    assert failure.value.code in {"invalid_file", "external_content"}
    assert not list((workspace / "exports").glob("[0-9a-f]*"))


@pytest.mark.parametrize(("first", "target"), [("docx", "odt"), ("odt", "docx")])
def test_internal_bookmark_and_empty_tracking_round_trip(service, first, target):
    root = service.workspace.root
    source = root / ("linked inside." + first)
    copy_package(
        root / ("brief." + first),
        source,
        {
            "word/document.xml": [
                (
                    b"<w:r><w:t>A-Toolbox fixture brief</w:t></w:r>",
                    b'<w:bookmarkStart w:id="20" w:name="Reference"/><w:r><w:t>A-Toolbox fixture brief</w:t></w:r><w:bookmarkEnd w:id="20"/>',
                ),
                (
                    b"<w:r><w:t>Second page marker</w:t></w:r>",
                    b'<w:hyperlink w:anchor="Reference"><w:r><w:t>Second page marker</w:t></w:r></w:hyperlink>',
                ),
            ],
            "word/settings.xml": [
                (b"</w:settings>", b'<w:trackRevisions w:val="true"/></w:settings>')
            ],
            "content.xml": [
                (b"<office:text>", b"<office:text><text:tracked-changes/>"),
                (
                    b"A-Toolbox fixture brief",
                    b'<text:bookmark-start text:name="Reference"/>A-Toolbox fixture brief<text:bookmark-end text:name="Reference"/>',
                ),
                (
                    b"Second page marker",
                    b'<text:a xlink:type="simple" xlink:href="#Reference">Second page marker</text:a>',
                ),
            ],
        },
    )
    for fmt in (target, first):
        result = invoke(
            service,
            "document_convert",
            path=source.relative_to(root).as_posix(),
            target_format=fmt,
        )
        source = root / result["output"]["path"]
        with ZipFile(source) as package:
            if fmt == "odt":
                xml = ElementTree.fromstring(package.read("content.xml"))
                link = xml.find(".//{*}a")
                assert link.get("{http://www.w3.org/1999/xlink}href") == "#Reference"
            else:
                xml = ElementTree.fromstring(package.read("word/document.xml"))
                link = xml.find(".//{*}hyperlink")
                assert (
                    link.get(
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}anchor"
                    )
                    == "Reference"
                )


@pytest.mark.parametrize(
    "change", ["none", "cells", "text", "picture", "break-position"]
)
def test_worker_independently_checks_body_after_writer_returns(
    tmp_path, monkeypatch, change
):
    from a_toolbox.contracts import WorkerContext
    from a_toolbox.providers import documents

    assets = Path(__file__).parent / "fixtures/assets"
    source = assets / "brief.odt"
    native = assets / "brief.docx"
    # Match the native ODT's break-before with a trailing run break in the preceding paragraph.
    document = [
        (b"</w:drawing></w:r></w:p><w:p><w:r><w:br", b"</w:drawing></w:r><w:r><w:br")
    ]
    changes = {"word/document.xml": document}
    if change == "cells":
        document.append((b"</w:tc><w:tc>", b"</w:tc></w:tr><w:tr><w:tc>"))
    elif change == "text":
        document.append((b"A-Toolbox fixture brief", b"A-Toolbox edited brief"))
    elif change == "picture":
        with ZipFile(native) as package:
            changes["word/media/image1.png"] = [
                (
                    package.read("word/media/image1.png"),
                    (assets / "alpha.png").read_bytes(),
                )
            ]
    elif change == "break-position":
        document.extend(
            [
                (b'<w:r><w:br w:type="page"/></w:r>', b""),
                (b"<w:t>Interview</w:t>", b'<w:t>Interview</w:t><w:br w:type="page"/>'),
            ]
        )

    def emit_package(command, **kwargs):
        copy_package(native, tmp_path / "brief.docx", changes)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(documents.subprocess, "run", emit_package)
    result = tmp_path / "result.docx"
    context = WorkerContext(
        {"soffice": "soffice"},
        {"LibreOffice": "fixture"},
        1,
        1 << 24,
        str(tmp_path / "profile"),
    )
    args = ("document_convert", source, result, {"target_format": "docx"}, context)
    if change == "none":
        assert documents.run(*args).properties["picture_count"] == 1
        assert result.is_file()
    else:
        with pytest.raises(ToolError) as failure:
            documents.run(*args)
        assert failure.value.code == "invalid_output" and not result.exists()


@pytest.mark.parametrize(
    ("fmt", "part", "before", "after"),
    [
        (
            "docx",
            "word/document.xml",
            b"</w:body>",
            b"</w:body><w:body><w:p/></w:body>",
        ),
        ("odt", "content.xml", b"<office:body>", b"<office:body><office:spreadsheet/>"),
    ],
)
def test_package_must_declare_a_single_unambiguous_document_body(
    tmp_path, fmt, part, before, after
):
    from a_toolbox.providers.documents import check_package

    source = Path(__file__).parent / "fixtures/assets" / ("brief." + fmt)
    candidate = tmp_path / ("ambiguous." + fmt)
    copy_package(source, candidate, {part: [(before, after)]})
    with pytest.raises(ToolError) as failure:
        check_package(candidate, 1 << 24, editable=True)
    assert failure.value.code == "invalid_file"


@pytest.mark.parametrize("side", ["before", "after"])
@pytest.mark.parametrize("applied", ["named", "inherited", "unused", "overridden"])
def test_only_effective_table_page_breaks_are_refused(tmp_path, side, applied):
    from a_toolbox.providers.documents import check_package

    native = Path(__file__).parent / "fixtures/assets/brief.odt"
    candidate = tmp_path / "grid.odt"
    named = f'<style:style style:family="table" style:name="Paged"><style:table-properties fo:break-{side}="page"/></style:style>'
    override = (
        f'<style:table-properties fo:break-{side}="auto"/>'
        if applied == "overridden"
        else ""
    )
    child = f'<style:style style:family="table" style:name="Child" style:parent-style-name="Paged">{override}</style:style>'
    style = "Paged" if applied == "named" else "Child"
    attr = f' table:style-name="{style}"' if applied != "unused" else ""
    copy_package(
        native,
        candidate,
        {
            "styles.xml": [
                (b"</office:styles>", (named + "</office:styles>").encode())
            ],
            "content.xml": [
                (
                    b"</office:automatic-styles>",
                    (child + "</office:automatic-styles>").encode(),
                ),
                (
                    b'<table:table table:name="Assets"',
                    f'<table:table table:name="Assets"{attr}'.encode(),
                ),
            ],
        },
    )
    if applied in {"unused", "overridden"}:
        assert (
            check_package(candidate, 1 << 24, editable=True)[1]["page_break_count"] == 1
        )
    else:
        with pytest.raises(ToolError) as failure:
            check_package(candidate, 1 << 24, editable=True)
        assert failure.value.code == "unsupported_format"


@pytest.mark.parametrize("base", [".", "./", "file:///other/", "Pictures/"])
def test_writer_accepts_only_neutral_xml_base(tmp_path, base):
    from a_toolbox.providers.documents import check_package

    source = Path(__file__).parent / "fixtures/assets/brief.odt"
    candidate = tmp_path / "relative.odt"
    copy_package(
        source,
        candidate,
        {
            "content.xml": [
                (
                    b"<office:document-content ",
                    f'<office:document-content xml:base="{base}" '.encode(),
                )
            ]
        },
    )
    for editable in (False, True):
        if base in {".", "./"}:
            check_package(candidate, 1 << 24, editable=editable)
        else:
            with pytest.raises(ToolError) as failure:
                check_package(candidate, 1 << 24, editable=editable)
            assert failure.value.code == "external_content"


def test_legacy_pdf_keeps_packaged_picture_with_relative_xml_base(service):
    root = service.workspace.root
    candidate = root / "relative.odt"
    copy_package(
        root / "brief.odt",
        candidate,
        {
            "content.xml": [
                (
                    b"<office:document-content ",
                    b'<office:document-content xml:base="./" ',
                )
            ]
        },
    )
    result = invoke(service, "document_to_pdf", path=candidate.name)
    pages = PdfReader(root / result["output"]["path"]).pages
    assert len(pages) == result["properties"]["page_count"] == 2
    assert len(pages[0].images) == 1 and "Second page marker" in pages[1].extract_text()
