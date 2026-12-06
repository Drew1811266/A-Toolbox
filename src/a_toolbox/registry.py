"""One catalog drives MCP discovery, human-readable status and worker selection."""

import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from importlib import metadata, util
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from . import models
from .config import ENGINE_NAME, Settings
from .messages import Message

MATTING_EXTRA_HINT = "Install the matting extra for Pillow, NumPy and ONNX Runtime."
NARRATION_EXTRA_HINT = (
    "Install or repair the narration extra for the local speech synthesizer."
)
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,95}\Z")
EXTENSION = re.compile(r"[a-z0-9]{1,12}\Z")
MODULE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*\Z")


@dataclass
class Task:
    name: str
    title: str
    description: str
    input_label: str
    output_label: str
    formats: dict
    parameters: dict = field(default_factory=dict)
    required: list[str] = field(default_factory=list)

    @property
    def input_schema(self):
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "File path relative to this workspace.",
                },
                **self.parameters,
            },
            "required": ["path", *self.required],
            "additionalProperties": False,
        }


@dataclass
class Provider:
    id: str
    handler: str
    tasks: list[Task]
    api_major: int = 1
    required_engines: tuple[str, ...] = ()


@dataclass
class Row:
    provider: Provider
    task: Task
    state: str
    hint: str

    def public(self):
        task = self.task
        return {
            "provider": self.provider.id,
            "id": task.name,
            "name": task.title,
            "description": task.description,
            "input": task.input_label,
            "output": task.output_label,
            "state": self.state,
            "hint": str(self.hint),
        }


def missing(names, hint):
    return {name: ("Needs setup", hint) for name in names}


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
        "Generate English subtitles",
        "Transcribe English speech into editable, timed subtitles. Up to three minutes of audio.",
        "PCM WAV, MP3 or H.264 MP4 with AAC or MP3 audio",
        "SubRip (SRT)",
        dict.fromkeys(("wav", "mp3", "mp4"), ("srt", "application/x-subrip")),
        {
            "language": {
                "type": "string",
                "enum": ["en"],
                "default": "en",
                "description": "Spoken language. English is currently supported.",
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
        Provider("image", "a_toolbox.providers.image:run", [image, cutout]),
        Provider(
            "media",
            "a_toolbox.providers.media:run",
            [audio, video, cuts, subtitles, narration],
        ),
        Provider("documents", "a_toolbox.providers.documents:run", [doc]),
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
        self.issues = []
        self.rows = []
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
                self.rows.append(Row(p, task, state, hint))
        self.ready = {row.task.name: row for row in self.rows if row.state == "Ready"}

    def _check(self, declaration: Provider, settings: Settings):
        provider = declaration.id

        if provider == "image":
            if util.find_spec("PIL") is not None:
                try:
                    self.versions["Pillow"] = metadata.version("Pillow")
                except metadata.PackageNotFoundError:
                    pass
            if "Pillow" not in self.versions:
                return {
                    **missing(
                        ["image_resize"],
                        "Install or repair the image extra for Pillow.",
                    ),
                    **missing(["image_remove_background"], MATTING_EXTRA_HINT),
                }
            if hint := self._matting_setup(declaration, settings):
                return missing(["image_remove_background"], hint)
        elif provider == "documents":
            if not all(util.find_spec(m) for m in ("pypdf", "defusedxml")):
                return missing(["document_to_pdf"], "Install the documents extra.")
            exe = settings.executable("soffice")
            if not exe:
                return missing(
                    ["document_to_pdf"],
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
                return missing(
                    ["document_to_pdf"], "Configure a LibreOffice Writer executable."
                )
            self.engines["soffice"] = exe
            self.versions["LibreOffice"] = parts[1]
        elif provider == "media":
            names = [
                task.name for task in declaration.tasks if task.name != "text_to_speech"
            ]
            try:
                states = self._ffmpeg_setup(settings, names)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                failure = (
                    "Unavailable",
                    Message(
                        "Check the media engine configuration ({error}).",
                        error=type(exc).__name__,
                    ),
                )
                states = dict.fromkeys(names, failure)
            if hint := self._narration_setup(declaration, settings):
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

    def _ffmpeg_setup(self, settings, names):
        for name in ("ffmpeg", "ffprobe"):
            exe = settings.executable(name)
            if not exe:
                return missing(
                    names,
                    Message(
                        "Install FFmpeg with ffprobe or set engines.{engine}.",
                        engine=name,
                    ),
                )
            version = probe(exe, "-version").split()
            if len(version) < 3 or version[:2] != [name, "version"]:
                return missing(
                    names,
                    Message(
                        "Set engines.{engine} to a working {engine} executable.",
                        engine=name,
                    ),
                )
            self.engines[name] = exe
            self.versions[name] = version[2]
        exe = self.engines["ffmpeg"]
        filters = set(
            re.findall(
                r"^\s*[.A-Z|]+\s+(\w+)\s",
                probe(exe, "-hide_banner", "-filters"),
                re.MULTILINE,
            )
        )
        encoders = set(
            re.findall(
                r"^\s*[.A-Z]+\s+(\w+)\s",
                probe(exe, "-hide_banner", "-encoders"),
                re.MULTILINE,
            )
        )
        decoders = set(
            re.findall(
                r"^\s*[.A-Z]+\s+(\w+)\s",
                probe(exe, "-hide_banner", "-decoders"),
                re.MULTILINE,
            )
        )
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
