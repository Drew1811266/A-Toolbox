"""Read-only inputs, private job snapshots and atomic publication on one filesystem."""

import asyncio
import os
import re
import shutil
import stat
import uuid
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass, field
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
    subtitle_media: dict[str, str] = field(default_factory=dict)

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

    def source_directory(self, relative: str) -> Path:
        path = Path(relative)
        if (
            not relative
            or "\0" in relative
            or path.is_absolute()
            or PureWindowsPath(relative).anchor
            or ".." in path.parts
            or (os.name == "nt" and ":" in relative)
        ):
            raise ToolError(
                "outside_workspace", "Supply a folder relative to the workspace."
            )
        directory = self.root / path
        if directory.is_relative_to(self.root / "exports" / STAGING):
            raise ToolError(
                "outside_workspace", "Private staging folders cannot be searched."
            )
        if not directory.is_dir():
            raise ToolError("folder_not_found", "The selected folder does not exist.")
        return owned_dir(directory, self.root)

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

    def _copy_folder(self, job, relative, remaining, stop, extensions):
        root = self.source_directory(relative)
        job.source.mkdir()
        pending = [root]
        visited = selected = 0
        subtitles = []
        media = {}
        while pending and not stop.is_set():
            parent = owned_dir(pending.pop(), root)
            with os.scandir(parent) as entries:
                for entry in entries:
                    if stop.is_set():
                        return
                    visited += 1
                    if visited > 10000:
                        raise ToolError(
                            "size_limit", "Choose a folder with at most 10,000 entries."
                        )
                    path = Path(entry.path)
                    if (
                        entry.name.startswith(".")
                        or redirected(path)
                        or (root == self.root and path == self.root / "exports")
                    ):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(path)
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    suffix = path.suffix.lower()
                    if ".srt" in extensions and suffix in {
                        ".mp4",
                        ".mov",
                        ".mkv",
                        ".webm",
                        ".wav",
                        ".mp3",
                        ".flac",
                        ".m4a",
                        ".ogg",
                    }:
                        media.setdefault((parent, path.stem.casefold()), []).append(
                            path
                        )
                    if suffix in extensions:
                        if suffix == ".srt":
                            subtitles.append(path)
                        selected += 1
                        if selected > 256:
                            raise ToolError(
                                "size_limit",
                                "Choose a folder with at most 256 searchable files.",
                            )
                        destination = job.source / path.relative_to(root)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        remaining -= self._copy_file(
                            path.relative_to(self.root).as_posix(),
                            path,
                            destination,
                            remaining,
                            stop,
                        )
        for subtitle in subtitles:
            siblings = media.get((subtitle.parent, subtitle.stem.casefold()), [])
            if len(siblings) == 1:
                job.subtitle_media[subtitle.relative_to(self.root).as_posix()] = (
                    siblings[0].relative_to(self.root).as_posix()
                )

    @contextmanager
    def job(self, relative: str, max_input: int):
        with self._reserve(relative) as job:
            self._copy_sources(job, relative, max_input, Event())
            yield job

    @asynccontextmanager
    async def prepare(
        self, relative: str | None, max_input: int, *, assets=(), folder_extensions=None
    ):
        if assets:
            validate_asset_names(assets)
        directory = (
            self.source_directory(relative) if folder_extensions is not None else None
        )
        with self._reserve(None if directory is not None else relative) as job:
            if relative is None:
                yield job
                return
            stop = Event()
            if directory is None:
                work = self._copy_sources
                extra = assets
            else:
                job.source = job.folder / "collection"
                job.relative_source = directory.relative_to(self.root).as_posix()
                work = self._copy_folder
                extra = folder_extensions
            copying = asyncio.create_task(
                asyncio.to_thread(work, job, relative, max_input, stop, extra)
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
