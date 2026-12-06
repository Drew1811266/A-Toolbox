"""Repeat the format conversion study on the repository's own fixtures."""

import hashlib
import json
import subprocess
import tempfile
import wave
from fractions import Fraction
from pathlib import Path
from zipfile import ZipFile

from defusedxml import ElementTree
from PIL import Image, ImageChops, ImageOps, ImageStat
from PIL import __version__ as pillow_version
from pypdf import PdfReader

from a_toolbox.config import Settings
from a_toolbox.providers.documents import check_package

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "tests/fixtures/assets"
SPOKEN = ROOT / "tests/fixtures/spoken"


def run(*args):
    return subprocess.check_output(args, stdin=subprocess.DEVNULL, timeout=90)


def images(work):
    png, jpeg = work / "portrait.png", work / "matte.jpg"
    with Image.open(ASSETS / "portrait.jpg") as original:
        oriented = ImageOps.exif_transpose(original)
        oriented.save(png)
        with Image.open(png) as restored:
            assert restored.format == "PNG" and restored.size == (3000, 4000)
            assert restored.getexif().get(274, 1) == 1
            assert restored.tobytes() == oriented.tobytes()
    with Image.open(ASSETS / "alpha.png") as source:
        matte = Image.new("RGB", source.size, "white")
        matte.paste(source, mask=source.getchannel("A"))
        matte.save(jpeg, quality=90, subsampling=0)
        with Image.open(jpeg) as encoded:
            assert encoded.format == "JPEG" and encoded.size == source.size
            mae = ImageStat.Stat(ImageChops.difference(matte, encoded)).mean
            assert encoded.getpixel((0, 0)) == (255, 255, 255)
            assert max(mae) <= 2
            encoded.save(work / "matte.png")
            with Image.open(work / "matte.png") as decoded:
                assert (
                    decoded.format == "PNG" and decoded.tobytes() == encoded.tobytes()
                )
    return {"oriented_png_pixels_equal": True, "jpeg_mean_abs_error_rgb": mae}


def pcm(path):
    with wave.open(str(path), "rb") as audio:
        params = (
            audio.getframerate(),
            audio.getnchannels(),
            audio.getsampwidth(),
            audio.getnframes(),
        )
        digest = hashlib.sha256(audio.readframes(audio.getnframes())).hexdigest()
        return params, digest


def audio(work, ffmpeg):
    wav = ASSETS / "interview.wav"
    flac, restored = work / "interview.flac", work / "restored.wav"
    run(ffmpeg, "-v", "error", "-i", wav, "-c:a", "flac", flac)
    with flac.open("rb") as encoded:
        assert encoded.read(4) == b"fLaC"
    run(ffmpeg, "-v", "error", "-i", flac, "-c:a", "pcm_s16le", restored)
    source = pcm(wav)
    assert pcm(restored) == source
    return {"rate_channels_bytes_frames": source[0], "pcm_sha256": source[1]}


def video_signature(path, ffmpeg, ffprobe):
    probe = json.loads(
        run(
            ffprobe,
            "-v",
            "error",
            "-show_streams",
            "-show_packets",
            "-show_entries",
            "packet=stream_index,pts,dts,duration:"
            "stream=index,time_base,codec_name,codec_type:format_tags=major_brand",
            "-of",
            "json",
            path,
        )
    )
    expected_brand = "qt" if path.suffix == ".mov" else "isom"
    assert probe["format"]["tags"]["major_brand"].strip() == expected_brand
    result = {}
    for stream in probe["streams"]:
        kind = stream["codec_type"]
        scale = Fraction(stream["time_base"])
        ticks = [
            tuple(int(p[key]) * scale for key in ("pts", "dts", "duration"))
            for p in probe["packets"]
            if p["stream_index"] == stream["index"]
        ]
        options = (
            ["-fps_mode", "passthrough"] if kind == "video" else ["-c:a", "pcm_s16le"]
        )
        digest = (
            run(
                ffmpeg,
                "-v",
                "error",
                "-i",
                path,
                "-map",
                f"0:{stream['index']}",
                *options,
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            )
            .decode()
            .strip()
        )
        assert kind not in result
        result[kind] = (stream["codec_name"], ticks, digest)
    return result


def video(work, ffmpeg, ffprobe):
    src = SPOKEN / "briefing.mp4"
    previous = src
    baseline = video_signature(src, ffmpeg, ffprobe)
    assert set(baseline) == {"video", "audio"}
    for target in (work / "briefing.mov", work / "roundtrip.mp4"):
        run(ffmpeg, "-v", "error", "-i", previous, "-map", "0", "-c", "copy", target)
        assert video_signature(target, ffmpeg, ffprobe) == baseline
        previous = target
    return {
        kind: {
            "codec": codec,
            "packets": len(ticks),
            "first_pts_s": str(ticks[0][0]),
            "decoded_hash": digest,
        }
        for kind, (codec, ticks, digest) in baseline.items()
    }


def document_structure(path):
    check_package(path, 32 * 1024 * 1024)
    with ZipFile(path) as package:
        docx = path.suffix == ".docx"
        root = ElementTree.fromstring(
            package.read("word/document.xml" if docx else "content.xml")
        )
        table = root.find(".//{*}tbl" if docx else ".//{*}table")
        assert table is not None
        cells = table.findall(".//{*}tc" if docx else ".//{*}table-cell")
        assert ["".join(c.itertext()).strip() for c in cells] == ["Asset", "Interview"]
        assert root.find(".//{*}drawing" if docx else ".//{*}image") is not None


def documents(work, soffice):
    filters = {
        "odt": "writer8",
        "docx": "Office Open XML Text",
        "pdf": "writer_pdf_Export",
    }
    for first, other in (("docx", "odt"), ("odt", "docx")):
        source = ASSETS / ("brief." + first)
        document_structure(source)
        for target in (other, first, "pdf"):
            dest = work / (first + "-to-" + target)
            dest.mkdir()
            run(
                soffice,
                "-env:UserInstallation=" + (work / "writer").as_uri(),
                "--headless",
                "--convert-to",
                target + ":" + filters[target],
                "--outdir",
                dest,
                source,
            )
            source = dest / source.with_suffix("." + target).name
            if target != "pdf":
                document_structure(source)
        with source.open("rb") as stream:
            pages = PdfReader(stream).pages
            assert len(pages) == 2
            assert all(
                s in pages[0].extract_text()
                for s in ("A-Toolbox fixture brief", "Asset", "Interview")
            )
            assert (
                len(pages[0].images) > 0
                and "Second page marker" in pages[1].extract_text()
            )
    return {
        "starting_formats": ["docx", "odt"],
        "roundtrip_pages": 2,
        "table_and_picture": True,
    }


def main():
    settings = Settings.load(ROOT)
    paths = {
        name: settings.executable(name) for name in ("ffmpeg", "ffprobe", "soffice")
    }
    if missing := [name for name, path in paths.items() if path is None]:
        raise SystemExit("Configure the study engines first: " + ", ".join(missing))
    with tempfile.TemporaryDirectory(prefix="at-formats-") as temp:
        work = Path(temp).resolve()
        report = {
            "versions": {
                "Pillow": pillow_version,
                **{
                    name: run(path, "--version" if name == "soffice" else "-version")
                    .decode()
                    .splitlines()[0]
                    for name, path in paths.items()
                },
            },
            "image": images(work),
            "audio": audio(work, paths["ffmpeg"]),
            "video": video(work, paths["ffmpeg"], paths["ffprobe"]),
            "document": documents(work, paths["soffice"]),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
