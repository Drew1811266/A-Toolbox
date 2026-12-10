"""One catalog drives MCP discovery, human-readable status and worker selection."""

import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import InitVar, dataclass, field
from importlib import metadata, util
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from . import models
from .capabilities import Capabilities
from .config import ENGINE_NAME, Settings
from .contracts import ToolError
from .html_probe import qualify as qualify_chromium
from .library_tasks import library_tasks, sqlite_search_available
from .messages import Message
from .routes import EXTENSION, Route, Task, VideoDownloadTask, conversion_task
from .video_urls import QUALIFIED_SITES, SITE_NAMES

DOWNLOAD_EXTRA_HINT = (
    "Install the download extra for yt-dlp and its matching EJS package."
)
DENO_HINT = "Install Deno 2.3 or later or set engines.deno."
HTML_EXTRA_HINT = "Install the html extra for Playwright."
CHROMIUM_HINT = (
    "Install Playwright Chromium or set engines.chromium to a working Chromium browser."
)
MATTING_EXTRA_HINT = "Install the matting extra for Pillow, NumPy and ONNX Runtime."
NARRATION_EXTRA_HINT = (
    "Install or repair the narration extra for the local speech synthesizer."
)
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,95}\Z")
MODULE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*\Z")


@dataclass
class Provider:
    id: str
    handler: str
    tasks: list[Task]
    api_major: int = 1
    required_engines: tuple[str, ...] = ()


@dataclass
class RouteStatus:
    route: Route
    state: str
    hint: str

    def unavailable_error(self):
        return ToolError(
            "dependency_unavailable",
            f"The {self.route.source} to {self.route.target} conversion needs setup.",
            self.hint,
        )

    def public(self):
        route = self.route
        return {
            "source": route.source,
            "target": route.target,
            "extensions": list(route.extensions),
            "suffix": route.suffix,
            "mime_type": route.mime_type,
            "profile": route.profile,
            "constraints": route.constraints,
            "losses": route.losses,
            "state": self.state,
            "hint": self.hint,
        }


@dataclass
class Row:
    provider: Provider
    task: Task
    state: str
    hint: str
    available: InitVar[set[str] | None] = None
    routes: tuple[RouteStatus, ...] = field(init=False)
    site_hints: dict[str, str] = field(default_factory=dict, kw_only=True)
    mode_hints: dict[str, str] = field(default_factory=dict, kw_only=True)

    def __post_init__(self, available):
        directions = []
        for route in self.task.directions():
            state, hint = self.state, self.hint
            if state == "Ready" and available is not None:
                absent = [need for need in route.needs if need not in available]
                if absent:
                    state = "Needs setup"
                    hint = Message(
                        "Install a build with the following capabilities: {capabilities}.",
                        capabilities=", ".join(absent),
                    )
            directions.append(RouteStatus(route, state, hint))
        self.routes = tuple(directions)
        if self.task.routes and not any(r.state == "Ready" for r in self.routes):
            self.state = self.routes[0].state
            self.hint = self._setup_hint(self.routes)

    @staticmethod
    def _setup_hint(routes):
        first = routes[0].hint
        if all(entry.hint == first for entry in routes):
            return first
        return "See the setup instructions for each conversion in toolbox_status."

    def find_route(self, suffix, target):
        return next(
            (
                entry
                for entry in self.routes
                if suffix in entry.route.extensions and entry.route.target == target
            ),
            None,
        )

    @property
    def input_schema(self):
        schema = self.task.input_schema
        if self.task.routes:
            schema["properties"]["target_format"]["enum"] = sorted(
                {row.route.target for row in self.routes if row.state == "Ready"}
            )
        return schema

    def resolve(self, suffix, arguments):
        if self.task.routes:
            target = arguments["target_format"]
            if entry := self.find_route(suffix, target):
                if entry.state != "Ready":
                    raise entry.unavailable_error()
                route = entry.route
                if invalid := arguments.keys() - {
                    "path",
                    "target_format",
                    *route.options,
                }:
                    raise ToolError(
                        "invalid_arguments",
                        f"Options unavailable for {route.source} to {target}: {', '.join(sorted(invalid))}.",
                    )
                return route
        candidates = [r for r in self.routes if suffix in r.route.extensions]
        if not candidates:
            raise ToolError(
                "unsupported_format", f"Accepted files: {self.task.input_label}."
            )
        if not self.task.routes:
            return candidates[0].route
        source = candidates[0].route.source
        if target == source:
            raise ToolError(
                "invalid_arguments",
                f"The source is already {source}.",
                "Choose a different target_format.",
            )
        targets = ", ".join(
            sorted({r.route.target for r in candidates if r.state == "Ready"})
        )
        hint = (
            f"Available targets for {source}: {targets}."
            if targets
            else self._setup_hint(candidates)
        )
        raise ToolError(
            "unsupported_format",
            f"Unsupported conversion from {source} to {target}.",
            hint,
        )

    def public(self):
        task = self.task
        data = {
            "provider": self.provider.id,
            "id": task.name,
            "name": task.title,
            "description": task.description,
            "input": task.input_label,
            "output": task.output_label,
            "state": self.state,
            "hint": str(self.hint),
        }
        if task.routes:
            data["routes"] = [r.public() for r in self.routes]
        if self.mode_hints:
            data["modes"] = [
                {
                    "name": mode,
                    "state": "Needs setup"
                    if hint and self.state == "Ready"
                    else self.state,
                    "hint": hint or self.hint,
                }
                for mode, hint in self.mode_hints.items()
            ]
        if self.site_hints:
            data["sites"] = [
                {
                    "id": site,
                    "name": SITE_NAMES[site],
                    "state": "Needs setup"
                    if self.state == "Ready" and hint
                    else self.state,
                    "hint": hint or self.hint,
                    "qualification": "qualified"
                    if site in QUALIFIED_SITES
                    else "pilot",
                }
                for site, hint in self.site_hints.items()
            ]
        return data


def missing(names, hint):
    return {name: ("Needs setup", hint) for name in names}


def _site_label(sites):
    names = ", ".join(name for site, name in SITE_NAMES.items() if site in sites)
    return Message("Video URL from {sites}", sites=names)


def builtins():
    def integer(label, minimum):
        return {"type": "integer", "minimum": minimum, "description": label}

    image = Task(
        "image_resize",
        "Resize an image",
        "Fit the longest edge to a pixel limit.",
        "Still JPEG or PNG",
        "Same as input",
        {
            "jpg": ["jpg", "image/jpeg"],
            "jpeg": ["jpeg", "image/jpeg"],
            "png": ["png", "image/png"],
        },
        {
            "max_edge_px": integer(
                "Maximum edge in pixels. Smaller images keep their size.", 1
            )
        },
        ["max_edge_px"],
    )
    cutout = Task(
        "image_remove_background",
        "Remove an image background",
        "Keep the foreground of a portrait or single product photo as a cutout with soft edges.",
        "Still JPEG or PNG",
        "Transparent PNG",
        dict.fromkeys(("jpg", "jpeg", "png"), ("png", "image/png")),
    )
    audio = Task(
        "audio_trim",
        "Trim audio",
        "Save a time range from a mono or stereo recording.",
        "PCM WAV or MP3",
        "16-bit PCM WAV",
        dict.fromkeys(("wav", "mp3"), ("wav", "audio/wav")),
        {
            "start_ms": integer("Inclusive start in milliseconds.", 0),
            "end_ms": integer("Exclusive end in milliseconds.", 0),
        },
        ["start_ms", "end_ms"],
    )
    video = Task(
        "video_frame",
        "Extract a video frame",
        "Save the first frame at or after a chosen timestamp.",
        "H.264 MP4",
        "PNG",
        {"mp4": ["png", "image/png"]},
        {
            "time_ms": {
                "type": "number",
                "minimum": 0,
                "description": "Milliseconds from the first displayed frame. Fractional offsets are supported.",
            }
        },
        ["time_ms"],
    )
    download = VideoDownloadTask(
        "video_download",
        "Download a video",
        "Save one public video as an MP4. Internet access is required.",
        _site_label(QUALIFIED_SITES),
        "H.264 MP4",
        {"url": ("mp4", "video/mp4")},
    )
    viewport_dimension = {
        "type": "integer",
        "minimum": 2,
        "maximum": 3840,
        "multipleOf": 2,
    }
    html = Task(
        "html_render_video",
        "Render an HTML animation",
        "Render a local HTML animation to a silent MP4 at a fixed frame rate.",
        "Local HTML animation",
        "H.264 MP4",
        dict.fromkeys(("html", "htm"), ("mp4", "video/mp4")),
        {
            "duration_ms": {
                **integer("Animation duration in milliseconds.", 1),
                "maximum": 60_000,
            },
            "fps": {
                **integer("Output frames per second.", 1),
                "maximum": 60,
                "default": 30,
            },
            "width": {
                **viewport_dimension,
                "default": 1280,
                "description": "Even viewport width in pixels.",
            },
            "height": {
                **viewport_dimension,
                "default": 720,
                "description": "Even viewport height in pixels.",
            },
            "assets": {
                "type": "array",
                "minItems": 0,
                "maxItems": 64,
                "uniqueItems": True,
                "items": {"type": "string", "minLength": 1, "maxLength": 512},
                "description": "Local asset paths relative to the HTML file's directory. Use forward slashes.",
            },
        },
        ["duration_ms"],
    )
    cuts = Task(
        "video_detect_cuts",
        "Find video cuts",
        "List the first frame of each detected hard cut with a timestamp for frame extraction.",
        "H.264 MP4",
        "JSON cut list",
        {"mp4": ["json", "application/json"]},
    )
    subtitles = Task(
        "media_generate_subtitles",
        "Generate multilingual subtitles",
        "Create editable subtitles for up to 30 minutes of English, Chinese, Spanish, French, Japanese or Korean speech.",
        "PCM WAV, MP3 or H.264 MP4 with AAC or MP3 audio",
        "SubRip (SRT)",
        dict.fromkeys(("wav", "mp3", "mp4"), ("srt", "application/x-subrip")),
        {
            "language": {
                "type": "string",
                "enum": ["en", "zh", "es", "fr", "ja", "ko"],
                "default": "en",
                "description": "Spoken language of the recording. The default is English.",
            }
        },
    )
    narration = Task(
        "text_to_speech",
        "Read English text aloud",
        "Narrate up to 2,000 characters in the Heart or Michael voice.",
        "US English text (.txt, UTF-8)",
        "24 kHz mono PCM WAV",
        {"txt": ["wav", "audio/wav"]},
        {
            "voice": {
                "type": "string",
                "enum": list(models.VOICES),
                "default": models.DEFAULT_VOICE,
                "description": "English preset voice to use for the narration.",
            }
        },
    )
    doc = Task(
        "document_to_pdf",
        "Export a document to PDF",
        "Render the pages using local fonts.",
        "DOCX or ODT",
        "PDF",
        dict.fromkeys(("docx", "odt"), ("pdf", "application/pdf")),
    )
    return [
        Provider(
            "image",
            "a_toolbox.providers.image:run",
            [image, cutout, conversion_task("image_convert")],
        ),
        Provider(
            "media",
            "a_toolbox.providers.media:run",
            [
                audio,
                video,
                cuts,
                subtitles,
                narration,
                conversion_task("audio_convert"),
                conversion_task("video_convert"),
            ],
        ),
        Provider(
            "documents",
            "a_toolbox.providers.documents:run",
            [doc, conversion_task("document_convert")],
        ),
        Provider("download", "a_toolbox.providers.video_download:run", [download]),
        Provider("html", "a_toolbox.providers.html_render:run", [html]),
        Provider("library", "a_toolbox.providers.library:run", library_tasks()),
    ]


def read_extension(ep) -> Provider:
    # The entry point locates package data; loading metadata never imports the provider's code.
    if not MODULE.fullmatch(ep.value) or not NAME.fullmatch(ep.name):
        raise ValueError("Invalid provider entry point.")
    module, stem = ep.value.split(":")
    parts = module.split(".")
    relative = Path(*parts) / (stem + ".json")
    descriptor = Path(ep.dist.locate_file(relative))
    if not descriptor.is_file():  # Editable packages may use an import hook.
        spec = util.find_spec(parts[0])
        locations = spec.submodule_search_locations if spec else ()
        descriptor = next(
            (
                Path(p).joinpath(*parts[1:], stem + ".json")
                for p in locations or ()
                if Path(p).joinpath(*parts[1:], stem + ".json").is_file()
            ),
            descriptor,
        )
    if descriptor.stat().st_size > 256 * 1024:
        raise ValueError("Provider descriptor exceeds 256 KiB.")
    data = json.loads(descriptor.read_text(encoding="utf-8"))
    if not MODULE.fullmatch(data["handler"]):
        raise ValueError("Invalid provider handler.")
    if any("routes" in item for item in data["operations"]):
        raise ValueError(
            "External descriptors cannot declare directed routes in interface major 1."
        )
    tasks = [Task(**item) for item in data["operations"]]
    for task in tasks:
        if not NAME.fullmatch(task.name) or not all(
            isinstance(s, str) and s
            for s in (task.title, task.description, task.input_label, task.output_label)
        ):
            raise ValueError("Invalid operation name or display fields.")
        if (
            not task.formats
            or "path" in task.parameters
            or set(task.required) - task.parameters.keys()
        ):
            raise ValueError("Invalid operation formats or parameters.")
        for ext, output in task.formats.items():
            if (
                not EXTENSION.fullmatch(ext)
                or not isinstance(output, list)
                or len(output) != 2
            ):
                raise ValueError("Invalid format mapping.")
            if (
                not EXTENSION.fullmatch(output[0])
                or not isinstance(output[1], str)
                or "/" not in output[1]
            ):
                raise ValueError("Invalid output format.")
        try:
            Draft202012Validator.check_schema(task.input_schema)
        except SchemaError as exc:
            raise ValueError(f"Invalid schema for {task.name}: {exc.message}") from exc
    engines = data.get("required_engines", [])
    if not isinstance(engines, list) or not all(
        isinstance(e, str) and ENGINE_NAME.fullmatch(e) for e in engines
    ):
        raise ValueError("Invalid required engine name.")
    return Provider(ep.name, data["handler"], tasks, data["api_major"], tuple(engines))


def probe(executable: str, *args: str) -> str:
    result = subprocess.run(
        [executable, *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=8,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.stdout.decode("utf-8", "replace")


def check_handler(provider, handler=None, *, run_probe=False):
    """Import enabled handlers in the same interpreter and isolation as an export."""
    check = subprocess.run(
        [
            sys.executable,
            "-m",
            "a_toolbox.worker",
            "--probe-handler" if run_probe else "--check-handler",
            handler or provider.handler,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if check.returncode == 2:
        return (
            "Needs setup",
            Message(
                "Install or repair the Python dependencies for {provider}.",
                provider=provider.id,
            ),
        )
    if check.returncode:
        return "Unavailable", Message(
            "Check the installed {provider} handler.", provider=provider.id
        )
    return None


class Registry:
    def __init__(self, settings: Settings):
        self.engines = {}
        self.versions = {}
        self.capabilities = set()
        self._native = Capabilities(probe)
        self.issues = []
        self.rows = []
        self.search_modes = {}
        self.extraction_modes = {}
        self.download_hints = {
            site: "" for site in SITE_NAMES if site in settings.download_sites
        }
        providers = builtins()
        for ep in sorted(
            metadata.entry_points(group="a_toolbox.providers"),
            key=lambda e: (e.name, e.value),
        ):
            try:
                providers.append(read_extension(ep))
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                ImportError,
            ) as exc:
                self.issues.append(
                    {
                        "provider": ep.name,
                        "reason": Message(
                            "Cannot read provider descriptor: {reason}", reason=str(exc)
                        ),
                    }
                )
        ids = Counter(p.id for p in providers)
        names = Counter(
            t.name
            for p in providers
            if p.id in settings.enabled and p.api_major == 1
            for t in p.tasks
        )
        for p in providers:
            states = {}
            if p.id in settings.enabled and ids[p.id] == 1 and p.api_major == 1:
                try:
                    states = self._check(p, settings)
                    unchecked = [t.name for t in p.tasks if t.name not in states]
                    if unchecked and (failure := check_handler(p)):
                        states.update(dict.fromkeys(unchecked, failure))
                except (
                    OSError,
                    subprocess.SubprocessError,
                    ValueError,
                    ImportError,
                ) as exc:
                    states = {
                        t.name: (
                            "Unavailable",
                            Message(
                                "Check {provider} engine configuration ({error}).",
                                provider=p.id,
                                error=type(exc).__name__,
                            ),
                        )
                        for t in p.tasks
                    }
            for task in p.tasks:
                state, hint = states.get(task.name, ("Ready", ""))
                if ids[p.id] != 1:
                    state, hint = (
                        "Unavailable",
                        "Duplicate provider ID. Configure a unique provider.",
                    )
                elif p.api_major != 1:
                    state, hint = (
                        "Unavailable",
                        "Install a provider compatible with interface major 1.",
                    )
                elif p.id not in settings.enabled:
                    state, hint = (
                        "Disabled",
                        Message(
                            "Enable the {provider} provider in project configuration.",
                            provider=p.id,
                        ),
                    )
                elif names[task.name] > 1 or task.name == "toolbox_status":
                    state, hint = (
                        "Unavailable",
                        Message("Conflicting tool name {name}.", name=task.name),
                    )
                site_hints = (
                    self.download_hints if isinstance(task, VideoDownloadTask) else {}
                )
                if site_hints:
                    task.input_label = _site_label(site_hints)
                self.rows.append(
                    Row(
                        p,
                        task,
                        state,
                        hint,
                        self.capabilities,
                        site_hints=site_hints,
                        mode_hints={
                            "asset_search": self.search_modes,
                            "document_extract": self.extraction_modes,
                        }.get(task.name, {})
                        if p.id == "library"
                        else {},
                    )
                )
        self.ready = {row.task.name: row for row in self.rows if row.state == "Ready"}

    def _check(self, declaration: Provider, settings: Settings):
        provider = declaration.id
        task_names = {t.name for t in declaration.tasks}
        directed = any(t.routes for t in declaration.tasks)

        if provider == "image":
            if util.find_spec("PIL") is not None:
                try:
                    self.versions["Pillow"] = metadata.version("Pillow")
                except metadata.PackageNotFoundError:
                    pass
            if "Pillow" not in self.versions:
                return {
                    **missing(
                        ["image_resize", "image_convert"],
                        "Install or repair the image extra for Pillow.",
                    ),
                    **missing(["image_remove_background"], MATTING_EXTRA_HINT),
                }
            if directed:
                self.capabilities.update(self._native.pillow(self.versions["Pillow"]))
            if "image_remove_background" in task_names and (
                hint := self._matting_setup(declaration, settings)
            ):
                return missing(["image_remove_background"], hint)
        elif provider == "documents":
            if not all(util.find_spec(m) for m in ("pypdf", "defusedxml")):
                return missing(task_names, "Install the documents extra.")
            exe = settings.executable("soffice")
            if not exe:
                return missing(
                    task_names,
                    "Install LibreOffice Writer or set engines.soffice.",
                )
            with tempfile.TemporaryDirectory() as profile:
                version = probe(
                    exe,
                    "-env:UserInstallation=" + Path(profile).as_uri(),
                    "--headless",
                    "--version",
                ).strip()
            parts = version.split()
            if len(parts) < 2 or parts[0] != "LibreOffice":
                return missing(task_names, "Configure a LibreOffice Writer executable.")
            self.engines["soffice"] = exe
            self.versions["LibreOffice"] = parts[1]
            if directed:
                routes = [route for task in declaration.tasks for route in task.routes]
                try:
                    self.capabilities.update(self._native.writer(exe, version, routes))
                except (OSError, ValueError, subprocess.SubprocessError):
                    return missing(
                        [task.name for task in declaration.tasks if task.routes],
                        "Configure a LibreOffice Writer executable.",
                    )
        elif provider == "library":
            return self._library_setup(settings)
        elif provider == "download":
            if hint := self._download_setup(declaration, settings):
                return missing(task_names, hint)
        elif provider == "html":
            if hint := self._html_setup(settings):
                return missing(task_names, hint)
        elif provider == "media":
            names = task_names - {"text_to_speech"}
            try:
                states = self._ffmpeg_setup(settings, names, directed)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                failure = (
                    "Unavailable",
                    Message(
                        "Check the media engine configuration ({error}).",
                        error=type(exc).__name__,
                    ),
                )
                states = dict.fromkeys(names, failure)
            if "text_to_speech" in task_names and (
                hint := self._narration_setup(declaration, settings)
            ):
                states.update(missing(["text_to_speech"], hint))
            return states
        else:
            tasks = [task.name for task in declaration.tasks]
            for engine in declaration.required_engines:
                executable = settings.executable(engine)
                if not executable:
                    return missing(
                        tasks,
                        Message(
                            "Install {engine} or set engines.{engine}.", engine=engine
                        ),
                    )
                self.engines[engine] = executable
        return {}

    def _library_setup(self, settings):
        states = {}
        ocr = models.PACKS[models.OCR_MODEL]
        path = settings.model_directory / ocr.filename
        self.ocr_model = None
        self.extraction_modes = {"native": "", "ocr": ""}
        if not all(
            util.find_spec(module) for module in ("PIL", "tesserocr", "pypdfium2")
        ):
            self.extraction_modes["ocr"] = "Install the ocr extra for scanned PDFs."
        elif not models.verified(path, ocr):
            self.extraction_modes["ocr"] = Message(
                "Install verified weights with a-toolbox models install {model}.",
                model=models.OCR_MODEL,
            )
        else:
            self.ocr_model = path
            self.versions["ocr_model"] = models.OCR_MODEL
        pack = models.PACKS[models.VISUAL_MODEL]
        visual = settings.model_directory / pack.filename
        self.visual_model = None
        self.visual_hint = ""
        if not all(
            util.find_spec(module)
            for module in ("PIL", "numpy", "onnxruntime", "tokenizers")
        ):
            self.visual_hint = (
                "Install the visual extra for local image and video search."
            )
        elif not models.verified(visual, pack):
            self.visual_hint = Message(
                "Install verified weights with a-toolbox models install {model}.",
                model=models.VISUAL_MODEL,
            )
        else:
            self.visual_model = visual
            self.versions["visual_model"] = models.VISUAL_MODEL
        self.search_modes = {"text": "", "visual": self.visual_hint}
        if not sqlite_search_available():
            self.search_modes["text"] = "Use a Python build with SQLite FTS5."
            if self.visual_hint:
                states.update(missing(["asset_search"], self.search_modes["text"]))
        if util.find_spec("pypdf") is None:
            states.update(missing(["document_extract"], "Install the documents extra."))
        for name in ("ffprobe", "ffmpeg"):
            if name in self.versions or not (exe := settings.executable(name)):
                continue
            try:
                version = probe(exe, "-version").split()
                if len(version) >= 3 and version[:2] == [name, "version"]:
                    self.engines[name] = exe
                    self.versions[name] = version[2]
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if not (
            "ffprobe" in self.versions
            or util.find_spec("PIL")
            or util.find_spec("pypdf")
        ):
            states.update(
                missing(
                    ["asset_inspect"],
                    "Install the image or documents extra, or configure ffprobe.",
                )
            )
        return states

    def _ffmpeg_binaries(self, settings):
        for name in ("ffmpeg", "ffprobe"):
            if name in self.versions:
                continue
            exe = settings.executable(name)
            if not exe:
                return Message(
                    "Install FFmpeg with ffprobe or set engines.{engine}.", engine=name
                )
            version = probe(exe, "-version").split()
            if len(version) < 3 or version[:2] != [name, "version"]:
                return Message(
                    "Set engines.{engine} to a working {engine} executable.",
                    engine=name,
                )
            self.engines[name] = exe
            self.versions[name] = version[2]

    def _ffmpeg_table(self, engine, kind):
        exe, build = self.engines[engine], self.versions[engine]
        if kind in ("input_protocol", "output_protocol"):
            values = self._native.ffmpeg_protocols(exe, build)[kind]
        else:
            values = self._native.ffmpeg_table(exe, build, kind + "s")
        self.capabilities.update(f"{engine}.{kind}.{value}" for value in values)
        return values

    def _require_ffmpeg(self, requirements):
        missing = [
            f"{engine}.{kind}.{name}"
            for (engine, kind), names in requirements.items()
            for name in sorted(names - self._ffmpeg_table(engine, kind))
        ]
        if missing:
            return Message(
                "Install a build with the following capabilities: {capabilities}.",
                capabilities=", ".join(missing),
            )
        return None

    def _ffmpeg_setup(self, settings, names, directed):
        if hint := self._ffmpeg_binaries(settings):
            return missing(names, hint)
        filters = self._ffmpeg_table("ffmpeg", "filter")
        encoders = self._ffmpeg_table("ffmpeg", "encoder")
        decoders = self._ffmpeg_table("ffmpeg", "decoder")
        if directed:
            self._ffmpeg_table("ffmpeg", "demuxer")
            self._ffmpeg_table("ffmpeg", "muxer")
            self._ffmpeg_table("ffprobe", "demuxer")
        states = {}
        if not (
            {"atrim", "asetpts"} <= filters
            and "pcm_s16le" in encoders
            and {"mp3", "mp3float"} & decoders
        ):
            states.update(
                missing(
                    ["audio_trim"],
                    "Use an FFmpeg build with MP3 decoding, PCM WAV encoding and audio trimming.",
                )
            )
        if not (
            {"select", "setpts", "showinfo"} <= filters
            and "png" in encoders
            and "h264" in decoders
        ):
            states.update(
                missing(
                    ["video_frame"],
                    "Use an FFmpeg build with H.264 decoding, PNG encoding and frame selection.",
                )
            )
        if (
            "h264" not in decoders
            or not {
                "setpts",
                "settb",
                "scale",
                "format",
                "scdet",
                "signalstats",
                "metadata",
            }
            <= filters
        ):
            states.update(
                missing(
                    ["video_detect_cuts"],
                    "Use an FFmpeg build with H.264 decoding, scdet and signalstats.",
                )
            )
        if not (
            {"aresample", "asetpts"} <= filters
            and "pcm_s16le" in encoders
            and "aac" in decoders
            and {"mp3", "mp3float"} & decoders
        ):
            states.update(
                missing(
                    ["media_generate_subtitles"],
                    "Use FFmpeg with AAC and MP3 decoding, audio resampling and PCM WAV encoding.",
                )
            )
        elif hint := self._speech_setup(settings):
            states.update(missing(["media_generate_subtitles"], hint))
        return states

    def _download_setup(self, declaration, settings):
        pins = {"yt-dlp": (2026, 12, 6), "yt-dlp-ejs": (0, 9, 0)}
        try:
            installed = {name: metadata.version(name) for name in pins}
            for name, pin in pins.items():
                # The wheel's calendar version uses a zero-padded day (2026.12.06).
                version = installed[name]
                if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or (
                    tuple(map(int, version.split("."))) != pin
                ):
                    return DOWNLOAD_EXTRA_HINT
            if check_handler(
                declaration,
                "a_toolbox.providers.video_download:check_runtime",
                run_probe=True,
            ):
                return DOWNLOAD_EXTRA_HINT
        except (ImportError, OSError, subprocess.SubprocessError):
            return DOWNLOAD_EXTRA_HINT
        self.versions.update(installed)
        if "youtube" in self.download_hints:
            self.download_hints["youtube"] = self._download_deno_hint(settings)
            if all(self.download_hints.values()):
                return DENO_HINT
        if hint := self._ffmpeg_binaries(settings):
            return hint
        # The verifier reopens the MOV container and decodes both tracks to the null muxer.
        common_hint = self._require_ffmpeg(
            {
                ("ffmpeg", "decoder"): {"h264", "aac"},
                ("ffmpeg", "demuxer"): {"mov"},
                ("ffprobe", "demuxer"): {"mov"},
                ("ffmpeg", "muxer"): {"null"},
                ("ffmpeg", "encoder"): {"wrapped_avframe", "pcm_s16le"},
                # The default graphs pass video through and convert planar AAC samples to s16.
                ("ffmpeg", "filter"): {
                    "buffer",
                    "null",
                    "buffersink",
                    "abuffer",
                    "anull",
                    "aresample",
                    "aformat",
                    "abuffersink",
                },
                ("ffmpeg", "input_protocol"): {"file"},
                ("ffmpeg", "output_protocol"): {"pipe"},
                ("ffprobe", "input_protocol"): {"file"},
            }
        )
        if common_hint:
            return common_hint
        if "bilibili" in self.download_hints:
            self.download_hints["bilibili"] = (
                self._require_ffmpeg(
                    {
                        ("ffmpeg", "muxer"): {"mp4"},
                        ("ffmpeg", "output_protocol"): {"file"},
                    }
                )
                or ""
            )
        if all(self.download_hints.values()):
            return next(iter(self.download_hints.values()))
        return None

    def _download_deno_hint(self, settings):
        deno = settings.executable("deno")
        if deno:
            try:
                match = re.match(
                    r"deno ([0-9]+\.[0-9]+\.[0-9]+)(?:\s|$)", probe(deno, "--version")
                )
            except (OSError, subprocess.SubprocessError):
                return DENO_HINT
            if match and tuple(map(int, match[1].split("."))) >= (2, 3, 0):
                self.engines["deno"] = deno
                self.versions["deno"] = match[1]
                return ""
        return DENO_HINT

    def _html_setup(self, settings):
        try:
            version = metadata.version("playwright")
            if os.name == "posix" and metadata.version("psutil") != "7.2.2":
                return HTML_EXTRA_HINT
        except metadata.PackageNotFoundError:
            return HTML_EXTRA_HINT
        if version != "1.65.3":
            return HTML_EXTRA_HINT
        executable = None
        if "chromium" in settings.engine_paths:
            executable = settings.executable("chromium")
            if not executable:
                return CHROMIUM_HINT
        try:
            browser = qualify_chromium(executable)
        except ToolError as exc:
            return (
                HTML_EXTRA_HINT
                if exc.code == "dependency_unavailable"
                else CHROMIUM_HINT
            )
        except (OSError, subprocess.SubprocessError):
            return CHROMIUM_HINT
        self.versions.update({"Playwright": version, "Chromium": browser.version})
        self.engines["chromium"] = browser.properties["executable"]
        if hint := self._ffmpeg_binaries(settings):
            return hint
        if hint := self._require_ffmpeg(
            {
                ("ffmpeg", "demuxer"): {"image2pipe"},
                ("ffmpeg", "decoder"): {"png"},
                ("ffmpeg", "encoder"): {"libx264"},
                ("ffmpeg", "muxer"): {"mp4"},
                ("ffmpeg", "filter"): {
                    "buffer",
                    "null",
                    "scale",
                    "format",
                    "buffersink",
                },
                # The faststart pass rereads the output file to move the movie header.
                ("ffmpeg", "input_protocol"): {"pipe", "file"},
                ("ffmpeg", "output_protocol"): {"file"},
                ("ffprobe", "demuxer"): {"mov"},
                ("ffprobe", "decoder"): {"h264"},
                ("ffprobe", "input_protocol"): {"file"},
            }
        ):
            return hint
        # Some libx264 builds accept high-bit-depth input only.
        try:
            encoder = probe(
                self.engines["ffmpeg"], "-hide_banner", "-h", "encoder=libx264"
            )
        except (OSError, subprocess.SubprocessError):
            encoder = ""
        formats = re.search(
            r"(?m)^\s*Supported pixel formats:[ \t]*([^\r\n]*)", encoder
        )
        if not formats or "yuv420p" not in formats[1].split():
            return Message(
                "Install a build with the following capabilities: {capabilities}.",
                capabilities="ffmpeg.encoder.libx264.yuv420p",
            )
        return None

    def _narration_setup(self, declaration, settings):
        try:
            if not all(
                util.find_spec(module)
                for module in ("numpy", "onnxruntime", "espeakng_loader", "phonemizer")
            ):
                return NARRATION_EXTRA_HINT
            version = metadata.version("onnxruntime")
            pack = models.PACKS[models.NARRATION_MODEL]
            path = settings.model_directory / pack.filename
            if not models.verified(path, pack):
                return Message(
                    "Install verified voices with a-toolbox models install {model}.",
                    model=models.NARRATION_MODEL,
                )
            if check_handler(
                declaration,
                "a_toolbox.providers.narration:check_runtime",
                run_probe=True,
            ):
                return NARRATION_EXTRA_HINT
        except (OSError, ImportError, subprocess.SubprocessError):
            return NARRATION_EXTRA_HINT
        self.narration_model = path
        self.versions["ONNX Runtime"] = version
        self.versions["narration_model"] = models.NARRATION_MODEL
        return None

    def _matting_setup(self, declaration, settings):
        try:
            if not all(util.find_spec(module) for module in ("onnxruntime", "numpy")):
                return MATTING_EXTRA_HINT
            version = metadata.version("onnxruntime")
            pack = models.PACKS[models.MATTING_MODEL]
            path = settings.model_directory / pack.filename
            if not models.verified(path, pack):
                return Message(
                    "Install verified weights with a-toolbox models install {model}.",
                    model=models.MATTING_MODEL,
                )
            if check_handler(declaration, "a_toolbox.providers.matting:remove"):
                return MATTING_EXTRA_HINT
        except (OSError, ImportError, subprocess.SubprocessError):
            return MATTING_EXTRA_HINT
        self.matting_model = path
        self.versions["ONNX Runtime"] = version
        self.versions["matting_model"] = models.MATTING_MODEL
        return None

    def _speech_setup(self, settings):
        exe = settings.executable("whisper-cli")
        hint = "Install whisper.cpp with whisper-cli or set engines.whisper-cli."
        if not exe:
            return hint
        try:
            version = re.search(
                r"whisper\.cpp version:\s*(\S+)", probe(exe, "--version")
            )
            help_text = probe(exe, "--help")
        except (OSError, subprocess.SubprocessError):
            return hint
        if not version or not all(
            flag in help_text
            for flag in (
                "--output-json",
                "--output-file",
                "--max-context",
                "--max-len",
                "--split-on-word",
                "--suppress-nst",
                "--no-gpu",
            )
        ):
            return "Use a compatible whisper.cpp CLI. The qualified version is 1.9.6."
        name = settings.speech_model
        pack = models.PACKS[name]
        path = settings.model_directory / pack.filename
        if not models.verified(path, pack):
            return Message(
                "Install verified weights with a-toolbox models install {model}.",
                model=name,
            )
        self.speech_model = path
        self.engines["whisper-cli"] = exe
        self.versions["whisper.cpp"] = version[1]
        self.versions["speech_model"] = name
        return None

    def status(self):
        return {
            "tasks": [row.public() for row in self.rows],
            "engines": self.versions,
            "issues": [
                {**issue, "reason": str(issue["reason"])} for issue in self.issues
            ],
        }
