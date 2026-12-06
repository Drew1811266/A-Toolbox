import asyncio
import errno
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from .config import Settings
from .contracts import ToolError
from .registry import Registry
from .worker import supervise
from .workspace import Workspace


class Runtime:
    def __init__(self, settings: Settings, registry: Registry | None = None):
        self.settings = settings
        self.workspace = Workspace(settings.workspace)
        self.registry = registry if registry is not None else Registry(settings)
        self._busy = False

    async def call(self, name: str, arguments: dict):
        if name == "toolbox_status":
            if arguments:
                raise ToolError("invalid_arguments", "Status takes no arguments.")
            return self.registry.status()
        row = self.registry.ready.get(name)
        if row is None:
            known = next((r for r in self.registry.rows if r.task.name == name), None)
            if known:
                path = arguments.get("path") if isinstance(arguments, dict) else None
                if (
                    known.state == "Needs setup"
                    and known.task.routes
                    and isinstance(path, str)
                ):
                    entry = known.find_route(
                        Path(path).suffix[1:].lower(), arguments.get("target_format")
                    )
                    if entry:
                        raise entry.unavailable_error()
                raise ToolError(
                    "dependency_unavailable",
                    f"{known.task.title} is {known.state.lower()}.",
                    known.hint,
                )
            raise ToolError("unknown_tool", "Unknown export tool.")
        invalid = next(
            Draft202012Validator(row.task.input_schema).iter_errors(arguments), None
        )
        if invalid:
            raise ToolError("invalid_arguments", invalid.message[:500])
        if self._busy:
            raise ToolError(
                "busy",
                "A conversion is already running.",
                "Retry after the active job finishes.",
                retryable=True,
            )
        self._busy = True
        limits = self.settings.limits
        try:
            source = self.workspace.source_path(arguments["path"])
            ext = source.suffix.lower().lstrip(".")
            route = row.resolve(ext, arguments)
            async with (
                asyncio.timeout(limits.timeout_seconds),
                self.workspace.prepare(
                    arguments["path"], limits.max_input_bytes
                ) as job,
            ):
                if source != self.workspace.root / job.relative_source:
                    raise ToolError(
                        "source_changed",
                        "The source changed before it could be read.",
                        retryable=True,
                    )
                candidate = job.output_dir / ("result." + route.suffix)
                payload = {
                    "handler": row.provider.handler,
                    "operation": name,
                    "source": str(job.source),
                    "output": str(candidate),
                    "arguments": {k: v for k, v in arguments.items() if k != "path"},
                    "context": {
                        "engines": self.registry.engines,
                        "versions": self.registry.versions,
                        "max_pixels": limits.max_pixels,
                        "max_output_bytes": limits.max_output_bytes,
                    },
                }
                if name == "media_generate_subtitles" and row.provider.id == "media":
                    payload["context"]["speech_model"] = str(self.registry.speech_model)
                if name == "image_remove_background" and row.provider.id == "image":
                    payload["context"]["matting_model"] = str(
                        self.registry.matting_model
                    )
                if name == "text_to_speech" and row.provider.id == "media":
                    payload["context"]["narration_model"] = str(
                        self.registry.narration_model
                    )
                with ExitStack() as resources:
                    if row.provider.id == "documents":
                        # Writer creates deeply nested paths. The supervisor owns a short profile
                        # and removes it after the entire converter tree has stopped.
                        payload["context"]["writer_profile"] = resources.enter_context(
                            TemporaryDirectory(prefix="at-writer-")
                        )
                    product = await supervise(
                        payload,
                        job.folder,
                        limits.timeout_seconds,
                        limits.max_output_bytes,
                    )
                if not candidate.is_file() or candidate.is_symlink():
                    raise ToolError(
                        "invalid_output",
                        "The provider did not create the expected file.",
                    )
                final = job.output_dir / (
                    Path(job.relative_source).stem + "." + route.suffix
                )
                if candidate != final:
                    candidate.rename(final)
                size = final.stat().st_size
                relative = job.publish(final, limits.max_output_bytes)
                return {
                    "operation": name,
                    "source": {"path": job.relative_source},
                    "output": {
                        "path": relative,
                        "mime_type": route.mime_type,
                        "bytes": size,
                    },
                    "properties": product.properties,
                    "engine": {"name": product.engine, "version": product.version},
                }
        except TimeoutError as exc:
            raise ToolError(
                "timeout", "The export exceeded its time limit.", "Try a smaller input."
            ) from exc
        except OSError as exc:
            code = (
                "insufficient_space"
                if exc.errno == errno.ENOSPC
                else "filesystem_error"
            )
            raise ToolError(
                code, "The workspace could not read the source or publish the export."
            ) from exc
        finally:
            self._busy = False
