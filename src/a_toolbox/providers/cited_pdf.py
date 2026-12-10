"""Extract numbered PDF pages and preserve the source lines used as citations."""

import csv
import io
import json
import math
from contextlib import ExitStack
from pathlib import Path

from a_toolbox import models
from a_toolbox.contracts import Product, ToolError

SCHEMA = "a-toolbox.document_extract.v1"
MAX_PAGES = 250
MAX_CHARACTERS = 2_000_000
MAX_LINES = 60_000


def check_page_count(count):
    if count > MAX_PAGES:
        raise ToolError("size_limit", f"Choose a PDF with at most {MAX_PAGES} pages.")


def native_pages(source):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        with source.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ToolError("invalid_file", "The file has no PDF header.")
            stream.seek(0)
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise ToolError("unsupported_format", "Supply an unencrypted PDF.")
            check_page_count(len(reader.pages))
            total = 0
            for page in reader.pages:
                text = page.extract_text(
                    extraction_mode="layout", layout_mode_space_vertically=False
                )
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                total += len(text)
                if total > MAX_CHARACTERS:
                    raise ToolError(
                        "size_limit",
                        "The extracted PDF text exceeds the character limit.",
                    )
                possible_scan = bool(page.get("/Contents")) and (
                    not lines or (len(text.strip()) < 48 and bool(page.images.keys()))
                )
                yield lines, possible_scan
    except (
        PyPdfError,
        ValueError,
        TypeError,
        KeyError,
        OSError,
        RecursionError,
        OverflowError,
    ) as exc:
        raise ToolError(
            "invalid_file", "The PDF page contents could not be read."
        ) from exc


def ocr_lines(tsv):
    # Join words on the same visible baseline, including a price set in a separate text block.
    rows = []
    fields = [
        "level",
        "page_num",
        "block_num",
        "par_num",
        "line_num",
        "word_num",
        "left",
        "top",
        "width",
        "height",
        "conf",
        "text",
    ]
    for word in csv.DictReader(
        io.StringIO(tsv), fieldnames=fields, delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if word["level"] != "5" or not (text := (word["text"] or "").strip()):
            continue
        x, y, width, height = (
            int(word[key]) for key in ("left", "top", "width", "height")
        )
        rows.append((y + height / 2, x, height, text, y, x + width, y + height))
    bands = []
    for center, left, height, text, top, right, bottom in sorted(rows):
        if not bands or abs(center - bands[-1][0]) > 0.48 * max(
            1, min(height, bands[-1][1])
        ):
            bands.append((center, height, []))
        bands[-1][2].append((left, top, right, bottom, text))
    return [
        {
            "line": i,
            "text": " ".join(w[4] for w in sorted(words)),
            "bbox_px": [
                min(w[0] for w in words),
                min(w[1] for w in words),
                max(w[2] for w in words),
                max(w[3] for w in words),
            ],
        }
        for i, (_, _, words) in enumerate(bands, 1)
    ]


class OCR:
    def __init__(self, source, ctx, stack):
        import pypdfium2 as pdfium
        import tesserocr

        weights = Path(ctx.ocr_model)
        if not models.verified(weights, models.PACKS[models.OCR_MODEL]):
            raise ToolError(
                "dependency_unavailable", "The installed English OCR model has changed."
            )
        self.pdf = pdfium.PdfDocument(source)
        stack.callback(self.pdf.close)
        self.api = stack.enter_context(
            tesserocr.PyTessBaseAPI(path=str(weights.parent), lang="eng")
        )
        self.limit = min(ctx.max_pixels, 16_000_000)

    def page(self, index):
        with ExitStack() as stack:
            page = self.pdf[index]
            stack.callback(page.close)
            width, height = page.get_size()
            if not all(math.isfinite(n) and n > 0 for n in (width, height)):
                raise ToolError("invalid_file", "The PDF has an invalid page size.")
            scale = min(200 / 72, math.sqrt(self.limit / (width * height)))
            if math.ceil(width * scale) * math.ceil(height * scale) > self.limit:
                scale *= 0.99
            if (
                min(width * scale, height * scale) < 1
                or max(width * scale, height * scale) > 32000
            ):
                raise ToolError(
                    "size_limit", "The OCR page exceeds the image dimension limit."
                )
            bitmap = page.render(scale=scale)
            stack.callback(bitmap.close)
            with bitmap.to_pil() as image:
                self.api.SetImage(image)
                self.api.SetSourceResolution(max(1, round(72 * scale)))
                lines = ocr_lines(self.api.GetTSVText(0))
                return lines, list(image.size)


def run(operation, source, output, arguments, ctx):
    from pypdf import __version__

    mode = arguments.get("ocr", "auto")
    hint = "Install the ocr extra and run a-toolbox models install tesseract-eng-fast."
    if mode == "always" and not ctx.ocr_model:
        raise ToolError("dependency_unavailable", "English OCR needs setup.", hint)
    pages = []
    total = line_count = 0
    engine = None
    with ExitStack() as stack:
        for index, (native, possible_scan) in enumerate(native_pages(source), 1):
            page = {"page": index, "method": "native" if native else "empty"}
            lines = [{"line": i, "text": line} for i, line in enumerate(native, 1)]
            if mode == "always" or (mode == "auto" and possible_scan):
                if ctx.ocr_model:
                    engine = engine or OCR(source, ctx, stack)
                    scanned, size = engine.page(index - 1)
                    if scanned or not lines:
                        lines = scanned
                        page.update(
                            method="ocr" if lines else "empty", raster_size_px=size
                        )
                else:
                    page["issue"] = "ocr_unavailable"
            elif possible_scan and not lines:
                page["issue"] = "ocr_disabled"
            page.update(lines=lines, text="\n".join(line["text"] for line in lines))
            total += len(page["text"])
            line_count += len(lines)
            if total > MAX_CHARACTERS or line_count > MAX_LINES:
                raise ToolError(
                    "size_limit",
                    "The extracted PDF text exceeds the character or line limit.",
                )
            pages.append(page)
    if not any(p["text"] for p in pages) and any(
        p.get("issue") == "ocr_unavailable" for p in pages
    ):
        raise ToolError(
            "dependency_unavailable",
            "This PDF needs English OCR to read the scanned pages.",
            hint,
        )
    result = {
        "schema": SCHEMA,
        "source": {"path": arguments["source_path"]},
        "pages": pages,
    }
    content = json.dumps(result, ensure_ascii=False).encode("utf-8")
    if len(content) > ctx.max_output_bytes:
        raise ToolError("size_limit", "The page-cited report exceeds the output limit.")
    output.write_bytes(content)
    if json.loads(output.read_bytes()) != result:
        raise ToolError(
            "invalid_output", "The page-cited report could not be verified."
        )
    props = {
        "page_count": len(pages),
        "characters": total,
        "ocr_pages": [p["page"] for p in pages if p["method"] == "ocr"],
        "unreadable_pages": [p["page"] for p in pages if not p["text"]],
    }
    if engine:
        props["ocr_model"] = models.OCR_MODEL
    return Product(props, "pypdf", __version__)
