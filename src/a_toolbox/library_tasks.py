"""Declarations shared by local asset readers and their catalog entries."""

from contextlib import closing
from typing import ClassVar

from .routes import Task

IMAGES = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "gif": "GIF",
    "webp": "WEBP",
    "bmp": "BMP",
    "tif": "TIFF",
    "tiff": "TIFF",
}
MEDIA = {
    "wav": "wav",
    "flac": "flac",
    "mp3": "mp3",
    "ogg": "ogg",
    "mp4": "mov",
    "mov": "mov",
    "m4a": "mov",
    "mkv": "matroska",
    "webm": "matroska",
}
PDF = ("pdf",)
OFFICE = ("docx", "odt")
JSON_OUTPUT = ("json", "application/json")


def sqlite_search_available():
    try:
        import sqlite3
    except ImportError:
        return False
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE VIRTUAL TABLE test USING fts5(content, tokenize='trigram')"
            )
    except sqlite3.Error:
        return False
    return True


class FolderTask(Task):
    source_schema: ClassVar[dict] = {
        "type": "string",
        "minLength": 1,
        "description": "Workspace-relative folder. Use . for the workspace root.",
    }


def library_tasks():
    return [
        Task(
            "asset_inspect",
            "Inspect an asset",
            "Read file properties and find installed tasks that can use the file.",
            "Image, audio, video or document",
            "JSON inspection report",
            dict.fromkeys((*IMAGES, *MEDIA, *PDF, *OFFICE), JSON_OUTPUT),
        ),
        Task(
            "document_extract",
            "Read a PDF with page citations",
            "Extract text by page and keep lines together for citation.",
            "PDF",
            "JSON with numbered pages",
            {"pdf": JSON_OUTPUT},
            {
                "ocr": {
                    "type": "string",
                    "enum": ["auto", "off", "always"],
                    "default": "auto",
                    "description": "Read native text, use OCR on scans, or apply OCR to every page.",
                }
            },
        ),
        FolderTask(
            "asset_search",
            "Search inside a folder",
            "Find matching pages, subtitle cues or images in a local collection.",
            "Workspace folder",
            "JSON search results",
            {"folder": JSON_OUTPUT},
            {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 256,
                    "description": "Text or visual description to find.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["text", "visual"],
                    "default": "text",
                    "description": "Search written content or compare images and video frames.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                    "description": "Maximum number of matches to return.",
                },
            },
            ["query"],
        ),
    ]
