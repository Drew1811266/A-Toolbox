"""Search a bounded snapshot and return citations that open in the original workspace."""

import json
import re
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

from a_toolbox.contracts import Product, ToolError

from . import cited_pdf

TEXT_SUFFIXES = frozenset({".pdf", ".txt", ".md", ".srt", ".json"})
MAX_TEXT = 6_000_000
MAX_ROWS = 60_000
TIMECODE = re.compile(r"^(\d{1,3}):([0-5]\d):([0-5]\d)[,.](\d{3})$")


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def millis(code):
    match = TIMECODE.fullmatch(code)
    if not match:
        raise ValueError("Invalid subtitle timestamp.")
    h, m, s, ms = map(int, match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def entries(path):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        for page, (lines, possible_scan) in enumerate(cited_pdf.native_pages(path), 1):
            if not lines and possible_scan:
                yield None, {"page": page, "code": "ocr_required"}
            for line in lines:
                yield line, {"page": page}
        return
    if path.stat().st_size > 12 * 1024 * 1024:
        raise ToolError("size_limit", "A search text file exceeds 12 MiB.")
    text = path.read_text(encoding="utf-8-sig")
    if suffix == ".json":
        report = json.loads(text)
        if not isinstance(report, dict) or report.get("schema") != cited_pdf.SCHEMA:
            return
        for page in report["pages"]:
            number = page["page"]
            if type(number) is not int or number < 1:
                raise ValueError("Invalid cited page.")
            citation = {"page": number}
            source = report.get("source", {})
            ref = source.get("path") if isinstance(source, dict) else None
            if (
                isinstance(ref, str)
                and ref
                and not PureWindowsPath(ref).anchor
                and "\\" not in ref
                and "\0" not in ref
                and ".." not in PurePosixPath(ref).parts
                and ref.lower().endswith(".pdf")
            ):
                citation["cited_pdf"] = ref
            for line in page["text"].splitlines():
                yield line, citation
    elif suffix == ".srt":
        for cue in re.split(r"\n[ \t]*\n", text.strip()):
            lines = cue.strip().splitlines()
            if not lines:
                continue
            timing = 1 if lines[0].strip().isdigit() else 0
            begin, end = lines[timing].strip().split(" --> ")
            start, stop = millis(begin), millis(end)
            if stop <= start:
                raise ValueError("Invalid subtitle interval.")
            yield " ".join(lines[timing + 1 :]), {"start_ms": start, "end_ms": stop}
    else:
        for i, line in enumerate(text.splitlines(), 1):
            yield line, {"line": i}


def text_search(source, query, prefix, limit):
    import sqlite3
    from contextlib import closing

    remaining = MAX_TEXT
    records = []
    skipped = []
    with closing(sqlite3.connect(":memory:")) as db:
        # Trigrams support substring retrieval across scripts without a language-specific word segmenter.
        db.execute(
            "CREATE VIRTUAL TABLE passages USING fts5(content, tokenize='trigram')"
        )
        for path in sorted(source.rglob("*")):
            if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
                continue
            display = (Path(prefix) / path.relative_to(source)).as_posix()
            start = len(records)
            try:
                with db:
                    for line, loc in entries(path):
                        if line is None:
                            skipped.append({"path": display, **loc})
                            continue
                        value = normalize(line)
                        if not value:
                            continue
                        remaining -= len(value)
                        if remaining < 0 or len(records) >= MAX_ROWS:
                            raise ToolError(
                                "size_limit",
                                "Choose a folder with less searchable text.",
                            )
                        rowid = len(records) + 1
                        db.execute(
                            "INSERT INTO passages(rowid,content) VALUES(?,?)",
                            (rowid, value),
                        )
                        records.append((display, line, loc))
            except (
                UnicodeError,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                RecursionError,
                ImportError,
                ToolError,
            ) as exc:
                if isinstance(exc, ToolError) and exc.code == "size_limit":
                    raise
                del records[start:]
                reason = (
                    exc.code
                    if isinstance(exc, ToolError)
                    else (
                        "dependency_unavailable"
                        if isinstance(exc, ImportError)
                        else "invalid_file"
                    )
                )
                skipped.append({"path": display, "code": reason})
        value = normalize(query)
        if len(value) < 3:
            rows = db.execute(
                "SELECT rowid FROM passages WHERE instr(content,?)>0 ORDER BY rowid LIMIT ?",
                (value, limit),
            )
        else:
            literal = '"' + value.replace('"', '""') + '"'
            rows = db.execute(
                "SELECT rowid FROM passages WHERE passages MATCH ? ORDER BY rank,rowid LIMIT ?",
                (literal, limit),
            )
        hits = []
        for (rowid,) in rows:
            display, line, loc = records[rowid - 1]
            # Keep the match visible even when it falls far into a long paragraph.
            excerpt = " ".join(line.split())
            if len(excerpt) > 300:
                folded = normalize(excerpt)
                offset = max(0, folded.find(value) - 60)
                excerpt = folded[offset : offset + 300]
            hits.append({"path": display, **loc, "excerpt": excerpt, "mode": "text"})
    return hits, skipped


def run(operation, source, output, arguments, ctx):
    query = arguments["query"].strip()
    if not query or "\0" in query:
        raise ToolError("invalid_arguments", "Supply a nonempty search phrase.")
    mode = arguments.get("mode", "text")
    limit = arguments.get("limit", 10)
    prefix = arguments["source_prefix"]
    if mode == "visual":
        from importlib.metadata import version

        from . import visual_search

        hits, skipped = visual_search.search(source, query, prefix, limit, ctx)
        engine, build = "SigLIP 2 / ONNX Runtime", version("onnxruntime")
    else:
        import sqlite3

        hits, skipped = text_search(source, query, prefix, limit)
        for hit in hits:
            if media_path := arguments.get("subtitle_media", {}).get(hit["path"]):
                hit["subtitle_path"] = hit["path"]
                hit["path"] = media_path
        engine, build = "SQLite FTS5", sqlite3.sqlite_version
    result = {"query": query, "mode": mode, "matches": hits, "skipped": skipped}
    content = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(content) > ctx.max_output_bytes:
        raise ToolError("size_limit", "The search results exceed the output limit.")
    output.write_bytes(content)
    if json.loads(output.read_bytes()) != result:
        raise ToolError("invalid_output", "The search results could not be verified.")
    return Product(
        {
            "matches": hits,
            "count": len(hits),
            "skipped_files": len({item["path"] for item in skipped}),
            "mode": mode,
        },
        engine,
        build,
    )
