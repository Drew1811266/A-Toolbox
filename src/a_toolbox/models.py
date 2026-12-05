"""Operator-installed, revision-pinned speech weights. Inference never fetches files."""

import hashlib
import os
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Weights:
    filename: str
    size: int
    sha256: str

    @property
    def url(self):
        return f"https://huggingface.co/ggerganov/whisper.cpp/resolve/{REVISION}/{self.filename}"


REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
PACKS = {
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


def install(name, directory, source=None):
    pack = PACKS[name]
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / pack.filename
    if verified(target, pack):
        return target
    # Use a sibling temporary file so concurrent readers only see complete, verified weights.
    reader = (
        source.open("rb") if source else urllib.request.urlopen(pack.url, timeout=60)
    )
    temp = None
    try:
        with (
            reader,
            tempfile.NamedTemporaryFile(
                dir=directory, prefix=".install-", delete=False
            ) as writer,
        ):
            temp = Path(writer.name)
            count = 0
            digest = hashlib.sha256()
            while chunk := reader.read(1024 * 1024):
                count += len(chunk)
                if count > pack.size:
                    raise ValueError(f"The model exceeds the expected size for {name}.")
                digest.update(chunk)
                writer.write(chunk)
            if count != pack.size or digest.hexdigest() != pack.sha256:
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
