"""Operator-owned project configuration. Workspaces passed by the agent never select executables."""

import math
import os
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import models
from .contracts import DEFAULT_MAX_DOWNLOAD_BYTES
from .video_urls import QUALIFIED_SITES, SITE_NAMES

ENGINE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,95}\Z")


@dataclass(frozen=True)
class Limits:
    timeout_seconds: float = 90
    max_input_bytes: int = 256 * 1024 * 1024
    max_output_bytes: int = 128 * 1024 * 1024
    max_pixels: int = 40_000_000
    max_download_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES
    subtitle_timeout_seconds: float = 900


@dataclass(frozen=True)
class Settings:
    workspace: Path
    enabled: frozenset[str] = frozenset(
        {"image", "media", "documents", "download", "html", "library"}
    )
    engine_paths: dict[str, str] = field(default_factory=dict)
    limits: Limits = field(default_factory=Limits)
    model_directory: Path = field(default_factory=models.default_directory)
    speech_model: str = models.DEFAULT
    download_sites: frozenset[str] = QUALIFIED_SITES

    @classmethod
    def load(cls, workspace: Path, config: Path | None = None):
        root = workspace.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Workspace must be an existing directory.")
        if config is None:
            local = Path.cwd() / ".a-toolbox.local.toml"
            if not local.is_file():
                return cls(root)
            config = local
        with config.open("rb") as stream:
            data = tomllib.load(stream)
        if data.keys() - {"enabled", "engines", "limits", "models", "download"}:
            raise ValueError("Unknown A-Toolbox configuration key.")
        enabled = data.get("enabled", list(cls.enabled))
        if not isinstance(enabled, list) or not all(
            isinstance(p, str) and p for p in enabled
        ):
            raise ValueError("enabled must be a list of provider IDs.")
        engines = {}
        for name, value in data.get("engines", {}).items():
            if (
                not ENGINE_NAME.fullmatch(name)
                or not isinstance(value, str)
                or not value
            ):
                raise ValueError("Invalid executable in [engines].")
            engines[name] = str((config.parent / value).resolve())
        configured_limits = dict(data.get("limits", {}))
        if "timeout_seconds" in configured_limits:
            configured_limits.setdefault(
                "subtitle_timeout_seconds", configured_limits["timeout_seconds"]
            )
        limits = Limits(**configured_limits)
        for key, value in vars(limits).items():
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{key} must be positive and finite.")
            if not key.endswith("timeout_seconds") and type(value) is not int:
                raise ValueError(f"{key} must be an integer.")
        model_config = data.get("models", {})
        if not isinstance(model_config, dict) or model_config.keys() - {
            "directory",
            "speech",
        }:
            raise ValueError("Unknown setting in [models].")
        name = model_config.get("speech", models.DEFAULT)
        if not isinstance(name, str) or name not in models.SPEECH_PACKS:
            raise ValueError("Select a supported speech model in [models].")
        directory = models.default_directory()
        if "directory" in model_config:
            path = model_config["directory"]
            if not isinstance(path, str) or not path.strip():
                raise ValueError("models.directory must be a directory path.")
            directory = (config.parent / path).resolve()
        download = data.get("download", {})
        if not isinstance(download, dict) or download.keys() - {"sites"}:
            raise ValueError("Unknown setting in [download].")
        sites = download.get("sites", list(QUALIFIED_SITES))
        if (
            not isinstance(sites, list)
            or not sites
            or not all(isinstance(site, str) and site in SITE_NAMES for site in sites)
        ):
            raise ValueError(
                "download.sites must be a nonempty list of built-in video sites."
            )
        return cls(
            root, frozenset(enabled), engines, limits, directory, name, frozenset(sites)
        )

    def executable(self, name: str) -> str | None:
        if name in self.engine_paths:
            target = Path(self.engine_paths[name])
            return (
                str(target) if target.is_file() and os.access(target, os.X_OK) else None
            )
        commands = (
            ("soffice.com", "soffice")
            if name == "soffice" and os.name == "nt"
            else (name,)
        )
        for command in commands:
            if found := shutil.which(command):
                return str(Path(found).resolve())
        if name == "soffice" and os.name == "nt":
            target = (
                Path(os.environ.get("ProgramFiles", "C:/Program Files"))
                / "LibreOffice/program/soffice.com"
            )
            if target.is_file():
                return str(target)
        return None
