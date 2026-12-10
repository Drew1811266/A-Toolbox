import asyncio
import errno
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from .config import Settings
from .contracts import ToolError
from .library_tasks import FolderTask
from .registry import Registry
from .video_urls import URL_HINT, video_post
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
            # JSON Schema errors can quote the entire input, including query tokens.
            message = (
                URL_HINT if row.task.source_key == "url" else invalid.message[:500]
            )
            raise ToolError("invalid_arguments", message)
        if self._busy:
            raise ToolError(
                "busy",
                "A conversion is already running.",
                "Retry after the active job finishes.",
                retryable=True,
            )
        self._busy = True
        limits = self.settings.limits
        timeout = (
            limits.subtitle_timeout_seconds
            if name == "media_generate_subtitles" and row.provider.id == "media"
            else limits.timeout_seconds
        )
        try:
            folder_extensions = None
            if row.task.source_key == "url":
                post = video_post(arguments["url"])
                if post.site not in self.settings.download_sites:
                    raise ToolError(
                        "unsupported_url",
                        "This video site is not enabled in this installation.",
                    )
                if hint := row.site_hints.get(post.site):
                    raise ToolError(
                        "dependency_unavailable", "This video site needs setup.", hint
                    )
                source = None
                source_reference = {"url": post.url}
                basename = f"{post.site}-{post.id}"
                worker_arguments = {"url": post.url}
                route = row.resolve("url", arguments)
            elif isinstance(row.task, FolderTask):
                from .providers.asset_search import TEXT_SUFFIXES
                from .providers.visual_search import VISUAL_SUFFIXES

                if hint := row.mode_hints.get(arguments.get("mode", "text")):
                    raise ToolError(
                        "dependency_unavailable", "This search mode needs setup.", hint
                    )
                source = self.workspace.source_directory(arguments["path"])
                source_reference = {
                    "path": source.relative_to(self.workspace.root).as_posix()
                }
                basename = "search-results"
                worker_arguments = {k: v for k, v in arguments.items() if k != "path"}
                worker_arguments["source_prefix"] = source_reference["path"]
                folder_extensions = (
                    VISUAL_SUFFIXES
                    if arguments.get("mode") == "visual"
                    else TEXT_SUFFIXES
                )
                route = row.resolve("folder", arguments)
            else:
                source = self.workspace.source_path(arguments["path"])
                source_reference = {
                    "path": source.relative_to(self.workspace.root).as_posix()
                }
                basename = source.stem
                worker_arguments = {k: v for k, v in arguments.items() if k != "path"}
                route = row.resolve(source.suffix.lower().lstrip("."), arguments)
                if row.provider.id == "library" and name == "document_extract":
                    worker_arguments["source_path"] = source_reference["path"]
                if row.provider.id == "library" and name == "asset_inspect":
                    suffix = source.suffix[1:].lower()
                    worker_arguments["available_tasks"] = {
                        tool: [
                            entry.route.target
                            for entry in item.routes
                            if entry.state == "Ready"
                            and suffix in entry.route.extensions
                        ]
                        for tool, item in self.registry.ready.items()
                        if tool != name
                    }
            async with (
                asyncio.timeout(timeout),
                self.workspace.prepare(
                    arguments.get("path"),
                    limits.max_input_bytes,
                    folder_extensions=folder_extensions,
                    assets=worker_arguments.get("assets", ())
                    if row.provider.id == "html" and name == "html_render_video"
                    else (),
                ) as job,
            ):
                if (
                    source is not None
                    and job.relative_source != source_reference["path"]
                ):
                    raise ToolError(
                        "source_changed",
                        "The source changed before it could be read.",
                        retryable=True,
                    )
                if isinstance(row.task, FolderTask):
                    worker_arguments["subtitle_media"] = job.subtitle_media
                candidate = job.output_dir / ("result." + route.suffix)
                payload = {
                    "handler": row.provider.handler,
                    "operation": name,
                    "source": str(job.source) if job.source is not None else None,
                    "output": str(candidate),
                    "arguments": worker_arguments,
                    "context": {
                        "engines": self.registry.engines,
                        "versions": self.registry.versions,
                        "max_pixels": limits.max_pixels,
                        "max_output_bytes": limits.max_output_bytes,
                    },
                }
                if source is None:
                    payload["context"]["max_download_bytes"] = limits.max_download_bytes
                if (
                    isinstance(row.task, FolderTask)
                    and worker_arguments.get("mode") == "visual"
                ):
                    payload["context"]["visual_model"] = str(self.registry.visual_model)
                if (
                    row.provider.id == "library"
                    and name == "document_extract"
                    and self.registry.ocr_model
                ):
                    payload["context"]["ocr_model"] = str(self.registry.ocr_model)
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
                        timeout,
                        limits.max_output_bytes,
                    )
                if not candidate.is_file() or candidate.is_symlink():
                    raise ToolError(
                        "invalid_output",
                        "The provider did not create the expected file.",
                    )
                final = job.output_dir / (basename + "." + route.suffix)
                if candidate != final:
                    candidate.rename(final)
                size = final.stat().st_size
                relative = job.publish(final, limits.max_output_bytes)
                return {
                    "operation": name,
                    "source": source_reference,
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
