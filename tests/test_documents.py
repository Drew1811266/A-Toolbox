import shutil
import subprocess
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from conftest import invoke
from PIL import Image, ImageChops, ImageFilter
from pypdf import PdfReader

from a_toolbox.contracts import ToolError


@pytest.mark.parametrize("source", ["brief.docx", "brief.odt"])
def test_pdf_pages_and_assets(service, source):
    r = invoke(service, "document_to_pdf", path=source)
    reader = PdfReader(service.workspace.root / r["output"]["path"])
    assert r["properties"]["page_count"] == len(reader.pages) == 2
    assert "Interview" in reader.pages[0].extract_text()
    assert "Second page marker" in reader.pages[1].extract_text()
    assert len(reader.pages[0].images) >= 1
    if renderer := shutil.which("pdftoppm"):
        output = service.workspace.root / "rendered"
        subprocess.run(
            [
                renderer,
                "-r",
                "72",
                "-png",
                service.workspace.root / r["output"]["path"],
                output,
            ],
            check=True,
        )
        kind = Path(source).suffix[1:]
        for page in (1, 2):
            reference = (
                Path(__file__).parent / "fixtures/references" / f"{kind}-{page}.png"
            )
            with (
                Image.open(reference) as expected,
                Image.open(output.with_name(f"rendered-{page}.png")) as actual,
            ):
                assert expected.size == actual.size
                # Compare the occupied regions in both directions with one pixel of font-rendering tolerance.
                expected_ink = expected.convert("L").point(
                    lambda value: 255 if value < 190 else 0
                )
                actual_ink = actual.convert("L").point(
                    lambda value: 255 if value < 190 else 0
                )
                for a, b in ((expected_ink, actual_ink), (actual_ink, expected_ink)):
                    missing = ImageChops.subtract(a, b.filter(ImageFilter.MaxFilter(3)))
                    assert missing.histogram()[255] < 0.06 * a.histogram()[255]


def test_linked_asset_rejected_before_render(service):
    received = []

    class Capture(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            self.send_response(204)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Capture) as listener:
        thread = threading.Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        try:
            check_link(service, f"http://127.0.0.1:{listener.server_port}/image.png")
        finally:
            listener.shutdown()
            thread.join()
    assert received == []


def check_link(service, url):
    src = service.workspace.root / "brief.docx"
    dest = service.workspace.root / "linked.docx"
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dest, "w") as b:
        for n in a.namelist():
            data = a.read(n)
            if n == "word/_rels/document.xml.rels":
                data = data.replace(
                    b'Target="media/image1.png"',
                    f'TargetMode="External" Target="{url}"'.encode(),
                )
            b.writestr(n, data)
    with pytest.raises(ToolError) as err:
        invoke(service, "document_to_pdf", path=dest.name)
    assert err.value.code == "external_content"


def test_corrupt_document_and_timeout(service):
    from dataclasses import replace

    from a_toolbox.runtime import Runtime

    (service.workspace.root / "bad.docx").write_bytes(b"incomplete office document")
    with pytest.raises(ToolError) as error:
        invoke(service, "document_to_pdf", path="bad.docx")
    assert error.value.code == "invalid_file"
    short = Runtime(
        replace(
            service.settings,
            limits=replace(service.settings.limits, timeout_seconds=0.1),
        ),
        service.registry,
    )
    with pytest.raises(ToolError) as error:
        invoke(short, "document_to_pdf", path="brief.docx")
    assert error.value.code == "timeout"
    assert not list((service.workspace.root / "exports").glob("[0-9a-f]*"))
