"""Operator-installed, revision-pinned weights. Inference uses verified local files."""

import hashlib
import os
import re
import ssl
import tempfile
import urllib.error
import urllib.request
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


SPEECH_PACKS = {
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
PACKS = {
    **SPEECH_PACKS,
    MATTING_MODEL: Weights(
        "birefnet-lite-matting-768-fp16.onnx",
        95_043_507,
        "5cd18865d2b548c41f2202b889af4240490cce72c63439691c66252fcad01176",
        "FixedSeed/lattice-vision",
        "05b78163725b64f55203468f26117cffd2d0de0b",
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


def verified(path, pack):
    try:
        with path.open("rb") as stream:
            return (
                os.fstat(stream.fileno()).st_size == pack.size
                and hashlib.file_digest(stream, "sha256").hexdigest() == pack.sha256
            )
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
            if source is None:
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
