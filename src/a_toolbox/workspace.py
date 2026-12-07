"""Read-only inputs, private job snapshots and atomic publication on one filesystem."""

import asyncio
import os
import re
import shutil
import stat
import uuid
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from threading import Event

import anyio
from filelock import FileLock, Timeout

from .contracts import ToolError
from .html_assets import validate_asset_names

STAGING = ".a-toolbox-staging"


def redirected(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def owned_dir(path: Path, root: Path, *, create: bool = False) -> Path:
    if create:
        path.mkdir(exist_ok=True)
    if (
        redirected(path)
        or path.resolve(strict=True) != path
        or not path.is_relative_to(root)
        or not path.is_dir()
    ):
        raise ToolError(
            "outside_workspace",
            "The export directory must be a real directory inside the workspace.",
        )
    return path


@dataclass
class Job:
    workspace: "Workspace"
    folder: Path
    source: Path | None
    relative_source: str | None

    @property
    def output_dir(self):
        return self.folder / "output"

    def publish(self, candidate: Path, max_bytes: int) -> str:
        root = self.workspace.root
        for directory in (
            self.folder.parent.parent,
            self.folder.parent,
            self.folder,
            self.output_dir,
        ):
            owned_dir(directory, root)
        if (
            candidate.parent != self.output_dir
            or redirected(candidate)
            or not candidate.is_file()
        ):
            raise ToolError(
                "invalid_output",
                "The provider must return a regular file in its output directory.",
            )
        if list(self.output_dir.iterdir()) != [candidate]:
            raise ToolError(
                "invalid_output", "The provider must produce exactly one output file."
            )
        size = candidate.stat().st_size
        if not 0 < size <= max_bytes:
            raise ToolError(
                "size_limit", "The export is empty or exceeds the output size limit."
            )
        dest = root / "exports" / self.folder.name
        if dest.exists() or dest.is_symlink():
            raise ToolError(
                "output_exists",
                "An export already exists for this job.",
                retryable=True,
            )
        self.output_dir.rename(dest)
        return (dest / candidate.name).relative_to(root).as_posix()


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("The workspace must be an existing directory.")

    def source_path(self, relative: str) -> Path:
        if not isinstance(relative, str) or not relative or "\0" in relative:
            raise ToolError("invalid_path", "Supply a workspace-relative file path.")
        windows_path = PureWindowsPath(relative)
        if (
            Path(relative).is_absolute()
            or windows_path.anchor
            or (os.name == "nt" and ":" in relative)
        ):
            raise ToolError(
                "outside_workspace",
                "Supply a path relative to the configured workspace.",
            )
        source = (self.root / relative).resolve()
        if not source.is_relative_to(self.root) or source.is_relative_to(
            self.root / "exports" / STAGING
        ):
            raise ToolError(
                "outside_workspace",
                "The source is outside the permitted workspace files.",
            )
        if not source.is_file():
            raise ToolError(
                "file_not_found", "The requested source is not a regular file."
            )
        return source

    def _staging(self):
        exports = owned_dir(self.root / "exports", self.root, create=True)
        return owned_dir(exports / STAGING, self.root, create=True)

    def _recover(self, staging: Path):
        for directory in staging.iterdir():
            if (
                not re.fullmatch("[a-f0-9]{32}", directory.name)
                or redirected(directory)
                or not directory.is_dir()
            ):
                continue
            marker = directory / "active.lock"
            if not marker.is_file() or redirected(marker):
                continue
            try:
                with FileLock(str(marker), timeout=0):
                    pass
            except Timeout:
                continue
            shutil.rmtree(owned_dir(directory, self.root))

    @contextmanager
    def _reserve(self, relative: str | None):
        source = self.source_path(relative) if relative is not None else None
        staging = self._staging()
        gate = FileLock(str(staging / "registry.lock"), timeout=3)
        with gate:
            self._recover(staging)
            folder = staging / uuid.uuid4().hex
            folder.mkdir()
            active = FileLock(str(folder / "active.lock"))
            active.acquire()
        try:
            (folder / "output").mkdir()
            snapshot = relative_source = None
            if source is not None:
                snapshot = folder / ("input" + source.suffix.lower())
                relative_source = source.relative_to(self.root).as_posix()
            yield Job(self, folder, snapshot, relative_source)
        finally:
            with gate:
                active.release()
                if folder.exists():
                    shutil.rmtree(owned_dir(folder, self.root))

    def _copy_file(self, relative, source, destination, max_input, stop):
        with source.open("rb") as src, destination.open("xb") as dst:
            before = os.fstat(src.fileno())
            verified = self.source_path(relative)
            if (
                verified != source
                or not stat.S_ISREG(before.st_mode)
                or not os.path.samestat(before, verified.stat())
            ):
                raise ToolError(
                    "source_changed",
                    "The source changed before it could be read.",
                    retryable=True,
                )
            if before.st_size > max_input:
                raise ToolError(
                    "size_limit", "The source exceeds the input size limit."
                )
            size = 0
            while not stop.is_set():
                block = src.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > max_input:
                    raise ToolError(
                        "size_limit", "The source exceeds the input size limit."
                    )
                dst.write(block)
            if stop.is_set():
                return size
            after = os.fstat(src.fileno())
            if size != before.st_size or after.st_mtime_ns != before.st_mtime_ns:
                raise ToolError(
                    "source_changed",
                    "The source changed while it was being read.",
                    retryable=True,
                )
            return size

    def _copy_sources(self, job, relative, max_input, stop, assets=()):
        source = self.root / job.relative_source
        remaining = max_input - self._copy_file(
            relative, source, job.source, max_input, stop
        )
        for name in assets:
            if stop.is_set():
                break
            relative_asset = (source.parent / name).relative_to(self.root).as_posix()
            asset = self.source_path(relative_asset)
            if not asset.is_relative_to(source.parent):
                raise ToolError(
                    "outside_workspace",
                    "An asset resolves outside the HTML file's directory.",
                )
            destination = job.folder / "assets" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            remaining -= self._copy_file(
                relative_asset, asset, destination, remaining, stop
            )

    @contextmanager
    def job(self, relative: str, max_input: int):
        with self._reserve(relative) as job:
            self._copy_sources(job, relative, max_input, Event())
            yield job

    @asynccontextmanager
    async def prepare(self, relative: str | None, max_input: int, *, assets=()):
        if assets:
            validate_asset_names(assets)
        with self._reserve(relative) as job:
            if relative is None:
                yield job
                return
            stop = Event()
            copying = asyncio.create_task(
                asyncio.to_thread(
                    self._copy_sources, job, relative, max_input, stop, assets
                )
            )
            try:
                await asyncio.shield(copying)
            except asyncio.CancelledError:
                stop.set()
                # Release file handles before removing the staging directory.
                with anyio.CancelScope(shield=True), suppress(OSError, ToolError):
                    await copying
                raise
            yield job
