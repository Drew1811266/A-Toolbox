"""Shared errors and result shapes used by the transport and isolated workers."""

from dataclasses import dataclass
from typing import Any

DEFAULT_MAX_DOWNLOAD_BYTES = 160 * 1024 * 1024


class ToolError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        hint: str | None = None,
        *,
        retryable: bool = False,
    ):
        super().__init__(message)
        self.code, self.message, self.hint, self.retryable = (
            code,
            message,
            hint,
            retryable,
        )

    def as_dict(self) -> dict:
        data = {"code": self.code, "message": self.message, "retryable": self.retryable}
        if self.hint:
            data["hint"] = self.hint
        return data


@dataclass(frozen=True)
class WorkerContext:
    engines: dict[str, str]
    versions: dict[str, str]
    max_pixels: int
    max_output_bytes: int
    writer_profile: str | None = None
    speech_model: str | None = None
    matting_model: str | None = None
    narration_model: str | None = None
    max_download_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES
    visual_model: str | None = None
    ocr_model: str | None = None


@dataclass(frozen=True)
class Product:
    """Return this after reopening and verifying the output passed to a provider."""

    properties: dict[str, Any]
    engine: str
    version: str


RESULT_SCHEMA = {
    "type": "object",
    "required": ["operation", "source", "output", "properties", "engine"],
    "properties": {
        "operation": {"type": "string"},
        "source": {
            "type": "object",
            "required": ["path"],
            "properties": {"path": {"type": "string"}},
        },
        "output": {
            "type": "object",
            "required": ["path", "mime_type", "bytes"],
            "properties": {
                "path": {"type": "string"},
                "mime_type": {"type": "string"},
                "bytes": {"type": "integer", "minimum": 1},
            },
        },
        "properties": {"type": "object"},
        "engine": {
            "type": "object",
            "required": ["name", "version"],
            "properties": {"name": {"type": "string"}, "version": {"type": "string"}},
        },
    },
}

URL_RESULT_SCHEMA = {
    **RESULT_SCHEMA,
    "properties": {
        **RESULT_SCHEMA["properties"],
        "source": {
            "type": "object",
            "required": ["url"],
            "properties": {"url": {"type": "string", "format": "uri"}},
            "additionalProperties": False,
        },
    },
}
