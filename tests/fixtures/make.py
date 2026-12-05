"""Regenerate the original acceptance assets with Pillow and a full FFmpeg build."""

import argparse
import hashlib
import io
import json
import math
import struct
import subprocess
import wave
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"


def zipped(path, items):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in items.items():
            entry = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            entry.compress_type = (
                zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            )
            archive.writestr(entry, content)


def briefs():
    icon = Image.new("RGB", (80, 40), "#276446")
    data = io.BytesIO()
    icon.save(data, "PNG")
    image = data.getvalue()
    from docx import Document
    from docx.shared import Inches, Pt
    from odf import draw, style, table, text
    from odf.opendocument import OpenDocumentText

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Liberation Sans"
    normal.font.size = Pt(12)
    doc.add_paragraph("A-Toolbox fixture brief")
    row = doc.add_table(rows=1, cols=2)
    row.style = "Table Grid"
    row.cell(0, 0).text, row.cell(0, 1).text = "Asset", "Interview"
    doc.add_picture(io.BytesIO(image), width=Inches(1))
    doc.add_page_break()
    doc.add_paragraph("Second page marker")
    doc.save(ASSETS / "brief.docx")

    odt = OpenDocumentText()
    normal = style.Style(name="Body", family="paragraph")
    normal.addElement(
        style.TextProperties(fontfamily="Liberation Sans", fontsize="12pt")
    )
    odt.styles.addElement(normal)
    new_page = style.Style(name="NextPage", family="paragraph", parentstylename=normal)
    new_page.addElement(style.ParagraphProperties(breakbefore="page"))
    odt.automaticstyles.addElement(new_page)
    odt.text.addElement(text.P(stylename=normal, text="A-Toolbox fixture brief"))
    grid = table.Table(name="Assets")
    grid.addElement(table.TableColumn(numbercolumnsrepeated=2))
    tr = table.TableRow()
    for label in ("Asset", "Interview"):
        cell = table.TableCell(valuetype="string")
        cell.addElement(text.P(stylename=normal, text=label))
        tr.addElement(cell)
    grid.addElement(tr)
    odt.text.addElement(grid)
    href = odt.addPicture("Pictures/marker.png", "image/png", image)
    frame = draw.Frame(width="1in", height="0.5in", anchortype="as-char")
    frame.addElement(
        draw.Image(href=href, type="simple", show="embed", actuate="onLoad")
    )
    paragraph = text.P()
    paragraph.addElement(frame)
    odt.text.addElement(paragraph)
    odt.text.addElement(text.P(stylename=new_page, text="Second page marker"))
    odt.save(str(ASSETS / "brief.odt"))
    for name in ("brief.odt", "brief.docx"):
        path = ASSETS / name
        with zipfile.ZipFile(path) as archive:
            items = {item: archive.read(item) for item in archive.namelist()}
        zipped(path, items)


def main(ffmpeg):
    ASSETS.mkdir(exist_ok=True)
    photo = Image.new("RGB", (4000, 3000), "#e0e8de")
    ImageDraw.Draw(photo).rectangle((0, 0, 900, 900), fill="#b82424")
    exif = Image.Exif()
    exif[274] = 6
    photo.save(ASSETS / "portrait.jpg", exif=exif, quality=85)
    png = Image.new("RGBA", (1200, 600), (24, 98, 64, 255))
    ImageDraw.Draw(png).rectangle((0, 0, 250, 250), fill=(1, 2, 3, 0))
    png.save(ASSETS / "alpha.png")
    with wave.open(str(ASSETS / "interview.wav"), "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(7 * 48000 * 2))
        wav.writeframes(
            b"".join(
                struct.pack("<h", round(12000 * math.cos(2 * math.pi * n / 100)))
                for n in range(4800)
            )
        )
        wav.writeframes(bytes((16 * 48000 - 7 * 48000 - 4800) * 2))
    base = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    subprocess.run(
        [
            *base,
            "-i",
            ASSETS / "interview.wav",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "96k",
            ASSETS / "interview.mp3",
        ],
        check=True,
    )
    cmd = [
        *base,
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        "160x90",
        "-framerate",
        "25",
        "-i",
        "pipe:0",
        "-vf",
        "scale=800:450:flags=neighbor",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-pix_fmt",
        "yuv420p",
        ASSETS / "numbered.mp4",
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        for n in range(351):
            img = Image.new("RGB", (160, 90), "#28362e")
            pen = ImageDraw.Draw(img)
            pen.text((5, 8), f"Frame {n:03}", fill="white")
            for bit in range(9):
                x = 5 + bit * 15
                pen.rectangle(
                    (x, 50, x + 9, 65), fill="white" if n & (1 << bit) else "black"
                )
            process.stdin.write(img.tobytes())
        process.stdin.close()
        if process.wait():
            raise RuntimeError("Fixture video encoding failed")
    subprocess.run(
        [
            *base,
            "-i",
            ASSETS / "numbered.mp4",
            "-vf",
            "select='eq(n,0)+eq(n,2)+eq(n,5)'",
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            ASSETS / "variable.mp4",
        ],
        check=True,
    )
    briefs()
    facts = {
        "portrait.jpg": "EXIF orientation 6, 4000 x 3000, red upper-left before orientation",
        "alpha.png": "1200 x 600, transparent upper-left",
        "interview.wav": "48 kHz mono, 16 s, tone starts at sample 336000",
        "interview.mp3": "MP3 of the same recording",
        "numbered.mp4": "25 Hz, 800 x 450, zero-based frame 300 at 12 s",
        "variable.mp4": "Frame times 0, 80, 200 ms with markers 0, 2, 5",
        "brief.docx": "Two pages, table, green image, second page marker; Liberation Sans",
        "brief.odt": "Two pages, table, green image, second page marker; Liberation Sans",
    }
    manifest = {
        name: {
            "sha256": hashlib.sha256((ASSETS / name).read_bytes()).hexdigest(),
            "expected": fact,
        }
        for name, fact in facts.items()
    }
    (HERE / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ffmpeg", default="ffmpeg")
    main(parser.parse_args().ffmpeg)
