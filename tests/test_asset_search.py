import json

from asset_workflow_fixtures import catalog_pdf, scanned_page
from conftest import invoke


def search(service, path, query, **args):
    result = invoke(service, "asset_search", path=path, query=query, **args)
    return json.loads((service.workspace.root / result["output"]["path"]).read_bytes())


def test_matches_pdf_subtitle_and_cjk_without_treating_query_as_sql(service):
    folder = service.workspace.root / "batch"
    folder.mkdir()
    catalog_pdf(folder / "catalog.pdf")
    (folder / "talk.srt").write_text(
        "1\n00:01:04,500 --> 00:01:06,750\nYellow suitcase\n", encoding="utf-8"
    )
    (folder / "notes.md").write_text("東京駅で集合\n한국어 자막\n", encoding="utf-8")
    (folder / "broken.srt").write_text("1\ninvalid\nYellow suitcase", encoding="utf-8")
    result = search(service, "batch", "yellow suitcase")
    assert {hit["path"] for hit in result["matches"]} == {
        "batch/catalog.pdf",
        "batch/talk.srt",
    }
    assert next(h for h in result["matches"] if "page" in h)["page"] == 2
    assert next(h for h in result["matches"] if "start_ms" in h)["start_ms"] == 64500
    assert result["skipped"] == [{"path": "batch/broken.srt", "code": "invalid_file"}]
    assert search(service, "batch", "東京")["matches"][0]["line"] == 1
    assert search(service, "batch", "한국어")["matches"][0]["line"] == 2
    assert search(service, "batch", '" OR *')["matches"] == []
    assert len(search(service, "batch", "yellow suitcase", limit=1)["matches"]) == 1


def test_search_extracted_pages_in_published_exports(service):
    root = service.workspace.root
    catalog_pdf(root / "catalog.pdf")
    extracted = invoke(service, "document_extract", path="catalog.pdf")
    result = search(service, "exports", "green suitcase")
    assert result["matches"][0]["path"] == extracted["output"]["path"]
    assert (
        result["matches"][0]["page"] == 2 and "65.00" in result["matches"][0]["excerpt"]
    )
    assert result["matches"][0]["cited_pdf"] == "catalog.pdf"


def test_text_search_identifies_scanned_pages_that_require_ocr(service):
    folder = service.workspace.root / "catalogs"
    folder.mkdir()
    scanned_page(folder / "scan.pdf")
    result = search(service, "catalogs", "suitcase")
    assert result["matches"] == []
    assert result["skipped"] == [
        {"path": "catalogs/scan.pdf", "page": 1, "code": "ocr_required"}
    ]


def test_subtitle_match_hands_back_the_unambiguous_media_file(service):
    root = service.workspace.root
    (root / "numbered.srt").write_text(
        "1\n00:00:01,250 --> 00:00:02,000\nYellow suitcase\n"
    )
    (hit,) = search(service, ".", "suitcase")["matches"]
    assert (hit["path"], hit["subtitle_path"], hit["start_ms"]) == (
        "numbered.mp4",
        "numbered.srt",
        1250,
    )
    (root / "numbered.wav").touch()
    (hit,) = search(service, ".", "suitcase")["matches"]
    assert hit["path"] == "numbered.srt" and "subtitle_path" not in hit
