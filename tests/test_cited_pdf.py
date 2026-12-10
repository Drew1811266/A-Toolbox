import asyncio
import json

import pytest
from asset_workflow_fixtures import catalog_pdf, scanned_page
from conftest import invoke, require
from pypdf import PdfReader, PdfWriter

from a_toolbox.contracts import ToolError


def test_native_page_citations_and_rows(service):
    root = service.workspace.root
    catalog_pdf(root / "catalog.pdf")
    response = invoke(service, "document_extract", path="catalog.pdf", ocr="off")
    report = json.loads((root / response["output"]["path"]).read_bytes())
    assert report["source"] == {"path": "catalog.pdf"}
    assert [p["page"] for p in report["pages"]] == [1, 2]
    assert report["pages"][1]["lines"] == [
        {"line": 1, "text": "Yellow suitcase 72.50"},
        {"line": 2, "text": "Green suitcase 65.00"},
    ]
    assert report["pages"][0]["method"] == "native"


def test_real_scanned_prices_and_mixed_document(service):
    require(service, "document_extract")
    if not service.registry.ocr_model:
        pytest.skip("Install the optional English OCR pack.")
    root = service.workspace.root
    catalog_pdf(root / "catalog.pdf")
    scanned_page(root / "scan.pdf")
    writer = PdfWriter()
    writer.append(root / "catalog.pdf")
    writer.append(root / "scan.pdf")
    writer.write(root / "mixed.pdf")
    response = invoke(service, "document_extract", path="mixed.pdf")
    report = json.loads((root / response["output"]["path"]).read_bytes())
    assert [p["method"] for p in report["pages"]] == ["native", "native", "ocr"]
    lines = report["pages"][2]["lines"]
    assert any(
        "Yellow suitcase" in row["text"] and "72.50" in row["text"] for row in lines
    )
    assert any(
        "Green suitcase" in row["text"] and "65.00" in row["text"] for row in lines
    )
    assert all("bbox_px" in row and row["line"] > 0 for row in lines)


def test_encrypted_and_missing_ocr_have_clear_outcomes(service, monkeypatch):
    require(service, "document_extract")
    root = service.workspace.root
    catalog_pdf(root / "catalog.pdf")
    encrypted = PdfWriter(clone_from=PdfReader(root / "catalog.pdf"))
    encrypted.encrypt("private")
    encrypted.write(root / "locked.pdf")
    with pytest.raises(ToolError) as error:
        asyncio.run(service.call("document_extract", {"path": "locked.pdf"}))
    assert error.value.code == "unsupported_format"
    scanned_page(root / "scan.pdf")
    monkeypatch.setattr(service.registry, "ocr_model", None)
    with pytest.raises(ToolError) as error:
        asyncio.run(service.call("document_extract", {"path": "scan.pdf"}))
    assert error.value.code == "dependency_unavailable"
    response = invoke(service, "document_extract", path="scan.pdf", ocr="off")
    assert response["properties"]["unreadable_pages"] == [1]
