"""Operator-installed, revision-pinned weights. Inference uses verified local files."""

import hashlib
import os
import re
import shutil
import ssl
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from http.client import IncompleteRead
from pathlib import Path

REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"


@dataclass(frozen=True)
class Weights:
    filename: str
    size: int
    sha256: str
    repository: str = "ggerganov/whisper.cpp"
    revision: str = REVISION

    @property
    def url(self):
        return f"https://huggingface.co/{self.repository}/resolve/{self.revision}/{self.filename}"


@dataclass(frozen=True)
class Bundle:
    filename: str
    size: int
    sha256: str
    files: tuple[Weights, ...]


class TessdataWeights(Weights):
    @property
    def url(self):
        return f"https://raw.githubusercontent.com/{self.repository}/{self.revision}/{self.filename}"


SPEECH_PACKS = {
    "whisper-small-q5_1": Weights(
        "ggml-small-q5_1.bin",
        190_085_487,
        "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb",
    ),
    "whisper-base-q5_1": Weights(
        "ggml-base-q5_1.bin",
        59_707_625,
        "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898",
    ),
    "whisper-tiny-q5_1": Weights(
        "ggml-tiny-q5_1.bin",
        32_152_673,
        "818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7",
    ),
}
DEFAULT = "whisper-base-q5_1"
MATTING_MODEL = "birefnet-lite-matting-768"
NARRATION_MODEL = "kokoro-en-v1-q8"
VISUAL_MODEL = "siglip2-base-int8"
OCR_MODEL = "tesseract-eng-fast"
VISUAL_REVISION = "dedd1e35000301332db9d8d769b3c0f9d5af72ad"
NARRATION_REVISION = "1939ad2a8e416c0acfeecc08a694d14ef25f2231"
VOICES = {"heart": "voices/af_heart.bin", "michael": "voices/am_michael.bin"}
DEFAULT_VOICE = "heart"
PACKS = {
    **SPEECH_PACKS,
    OCR_MODEL: TessdataWeights(
        "eng.traineddata",
        4_113_088,
        "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
        "tesseract-ocr/tessdata_fast",
        "87416418657359cb625c412a48b6e1d6d41c29bd",
    ),
    VISUAL_MODEL: Bundle(
        "siglip2-base-int8.zip",
        412_363_416,
        "3d2b01a9de9abda16d797bf8d96737419a9392ead0681fbd78d3a5fa811634c8",
        tuple(
            Weights(
                name,
                size,
                digest,
                "onnx-community/siglip2-base-patch16-224-ONNX",
                VISUAL_REVISION,
            )
            for name, size, digest in (
                (
                    "onnx/model_int8.onnx",
                    378_000_135,
                    "bfe28fe2ccdb685874586648035ea349593e487ce33bd0939b28813681a8f167",
                ),
                (
                    "tokenizer.json",
                    34_363_039,
                    "cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322",
                ),
            )
        ),
    ),
    MATTING_MODEL: Weights(
        "birefnet-lite-matting-768-fp16.onnx",
        95_043_507,
        "5cd18865d2b548c41f2202b889af4240490cce72c63439691c66252fcad01176",
        "FixedSeed/lattice-vision",
        "05b78163725b64f55203468f26117cffd2d0de0b",
    ),
    NARRATION_MODEL: Bundle(
        "kokoro-en-v1-q8.zip",
        93_409_577,
        "dc10d884d837fb84df4963bf13d87c86a43a65e2b976902da5595f2d05265911",
        tuple(
            Weights(
                path,
                size,
                digest,
                "onnx-community/Kokoro-82M-v1.0-ONNX",
                NARRATION_REVISION,
            )
            for path, size, digest in (
                (
                    "onnx/model_quantized.onnx",
                    92_361_116,
                    "fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478",
                ),
                (
                    "tokenizer.json",
                    3497,
                    "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34",
                ),
                (
                    VOICES["heart"],
                    522_240,
                    "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b",
                ),
                (
                    VOICES["michael"],
                    522_240,
                    "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1",
                ),
            )
        ),
    ),
}


def default_directory():
    if os.name == "nt":
        return (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
            / "A-Toolbox/models"
        )
    return (
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        / "a-toolbox/models"
    )


def matches_file(stream, pack):
    return (
        os.fstat(stream.fileno()).st_size == pack.size
        and hashlib.file_digest(stream, "sha256").hexdigest() == pack.sha256
    )


def verified(path, pack):
    try:
        with path.open("rb") as stream:
            return matches_file(stream, pack)
    except OSError:
        return False


DOWNLOAD_BLOCK = 8 * 1024 * 1024


def copy_bounded(reader, writer, limit):
    while chunk := reader.read(1024 * 1024):
        if writer.tell() + len(chunk) > limit:
            raise ValueError("The model exceeds the expected byte count.")
        writer.write(chunk)


def download(pack, writer):
    # A range-specific URL also keeps caching proxies from reusing a signed URL for another byte range.
    max_requests = (pack.size + DOWNLOAD_BLOCK - 1) // DOWNLOAD_BLOCK + 4
    failures = 0
    for _ in range(max_requests):
        start = writer.tell()
        if start == pack.size:
            return
        end = min(start + DOWNLOAD_BLOCK, pack.size) - 1
        request = urllib.request.Request(
            f"{pack.url}?download=true&offset={start}&retry={failures}",
            headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status == 206:
                    match = re.fullmatch(
                        r"bytes (\d+)-(\d+)/(\d+)",
                        response.headers.get("Content-Range", ""),
                    )
                    if not match or tuple(map(int, match.groups())) != (
                        start,
                        end,
                        pack.size,
                    ):
                        raise ValueError(
                            "The server returned an unexpected byte range for the model."
                        )
                    limit = end + 1
                elif response.status == 200:
                    # A full response is a valid fallback from a server that ignores Range.
                    writer.seek(0)
                    writer.truncate()
                    limit = pack.size
                else:
                    raise ValueError(
                        "The server returned an unexpected model response."
                    )
                copy_bounded(response, writer, limit)
            if writer.tell() == pack.size:
                return
            if writer.tell() == limit:
                continue
        except urllib.error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            exc.close()
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            IncompleteRead,
            ssl.SSLEOFError,
        ):
            pass
        failures += 1
        if failures > 4:
            break
    raise OSError(
        "The model download was interrupted. Retry the install or import the weights with --from-file."
    )


def write_bundle(pack, writer, source):
    # Fixed ZIP metadata makes downloads and directory imports identical on every OS.
    with zipfile.ZipFile(writer, "w") as archive:
        for member in pack.files:
            with tempfile.TemporaryFile() as data:
                if source is None:
                    download(member, data)
                else:
                    with (source / member.filename).open("rb") as reader:
                        copy_bounded(reader, data, member.size)
                size = data.tell()
                data.seek(0)
                if (
                    size != member.size
                    or hashlib.file_digest(data, "sha256").hexdigest() != member.sha256
                ):
                    raise ValueError(
                        f"The size or SHA-256 does not match {member.filename}."
                    )
                info = zipfile.ZipInfo(member.filename)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                data.seek(0)
                with archive.open(info, "w") as entry:
                    shutil.copyfileobj(data, entry, 1024 * 1024)


def install(name, directory, source=None):
    pack = PACKS[name]
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / pack.filename
    if verified(target, pack):
        return target
    # Use a sibling temporary file so concurrent readers only see complete, verified weights.
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=directory, prefix=".install-", delete=False
        ) as writer:
            temp = Path(writer.name)
            if isinstance(pack, Bundle) and (source is None or source.is_dir()):
                write_bundle(pack, writer, source)
            elif source is None:
                download(pack, writer)
            else:
                with source.open("rb") as reader:
                    copy_bounded(reader, writer, pack.size)
        if not verified(temp, pack):
            raise ValueError(f"The model size or SHA-256 does not match {name}.")
        try:
            os.replace(temp, target)
        except PermissionError:
            # On Windows a concurrent installer may have published weights now open by a reader.
            if not verified(target, pack):
                raise
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return target
