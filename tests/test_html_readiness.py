import asyncio
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator
from mcp.shared.memory import create_connected_server_and_client_session

from a_toolbox import registry as declarations
from a_toolbox.config import Settings
from a_toolbox.contracts import Product, ToolError
from a_toolbox.registry import CHROMIUM_HINT, HTML_EXTRA_HINT, Registry
from a_toolbox.runtime import Runtime
from a_toolbox.server import create_server


@pytest.fixture
def discovery(tmp_path, monkeypatch):
    paths = {}
    for name in ("chromium", "ffmpeg", "ffprobe"):
        path = tmp_path / name
        path.touch()
        path.chmod(0o755)
        paths[name] = str(path)
    options = Settings(tmp_path, enabled=frozenset({"html"}), engine_paths=paths)
    packages = {"playwright": "1.65.3", "psutil": "7.2.2"}
    answers = {
        ("ffmpeg", "-version"): "ffmpeg version fixture",
        ("ffprobe", "-version"): "ffprobe version fixture",
        ("ffmpeg", "-demuxers"): " D image2pipe PNG sequence",
        ("ffmpeg", "-decoders"): " V..... png PNG\n V..... h264 H.264",
        ("ffmpeg", "-encoders"): " V..... libx264 H.264\n V..... png PNG",
        ("ffmpeg", "-muxers"): " E mp4 MP4",
        ("ffmpeg", "-filters"): "\n".join(
            f" .. {name} filter"
            for name in (
                "buffer",
                "buffersink",
                "format",
                "null",
                "scale",
                "select",
                "setpts",
                "showinfo",
            )
        ),
        ("ffmpeg", "-protocols"): "Input:\n  file\n  pipe\nOutput:\n  file\n",
        ("ffprobe", "-protocols"): "Input:\n  file\nOutput:\n",
        ("ffprobe", "-demuxers"): " D mov,mp4 MOV",
        ("ffprobe", "-decoders"): " V..... h264 H.264",
        (
            "ffmpeg",
            "encoder=libx264",
        ): "    Supported pixel formats: yuv420p yuv420p10le",
    }
    native_calls = Counter()
    trials = []

    def version(name):
        if name not in packages:
            raise declarations.metadata.PackageNotFoundError(name)
        return packages[name]

    def probe(executable, *args):
        key = Path(executable).name, args[-1]
        native_calls[key] += 1
        return answers[key]

    def qualify(executable):
        trials.append(executable)
        path = executable or str(tmp_path / "managed" / "chromium")
        return Product({"executable": path}, "Chromium", "150.0")

    monkeypatch.setattr(declarations.metadata, "entry_points", lambda **kwargs: [])
    monkeypatch.setattr(declarations.metadata, "version", version)
    monkeypatch.setattr(declarations, "qualify_chromium", qualify)
    monkeypatch.setattr(declarations, "probe", probe)
    monkeypatch.setattr(declarations, "check_handler", lambda *args, **kwargs: None)
    return SimpleNamespace(
        options=options,
        packages=packages,
        answers=answers,
        native_calls=native_calls,
        trials=trials,
    )


def html_row(registry):
    return next(row for row in registry.rows if row.task.name == "html_render_video")


@pytest.mark.parametrize("managed", [False, True])
def test_ready_browser_selection_and_repeated_discovery(discovery, managed):
    options = discovery.options
    configured = options.engine_paths["chromium"]
    if managed:
        options = replace(
            options,
            engine_paths={
                k: v for k, v in options.engine_paths.items() if k != "chromium"
            },
        )
    runtime = Runtime(options)
    assert set(runtime.registry.ready) == {"html_render_video"}
    assert runtime.registry.engines["chromium"] == (
        str(options.workspace / "managed" / "chromium") if managed else configured
    )
    assert runtime.registry.versions == {
        "Playwright": "1.65.3",
        "Chromium": "150.0",
        "ffmpeg": "fixture",
        "ffprobe": "fixture",
    }
    row = html_row(runtime.registry)
    assert row.provider.handler == "a_toolbox.providers.html_render:run"
    assert {
        r.route.extensions[0]: (r.route.suffix, r.route.mime_type) for r in row.routes
    } == {"html": ("mp4", "video/mp4"), "htm": ("mp4", "video/mp4")}

    async def check():
        async with create_connected_server_and_client_session(
            create_server(runtime)
        ) as client:
            for _ in range(2):
                tools = {t.name: t for t in (await client.list_tools()).tools}
                assert tools["html_render_video"].inputSchema == row.input_schema
                tasks = (
                    await client.call_tool("toolbox_status", {})
                ).structuredContent["tasks"]
                assert (
                    next(t["state"] for t in tasks if t["id"] == "html_render_video")
                    == "Ready"
                )

    asyncio.run(check())
    assert discovery.trials == [None if managed else configured]
    assert discovery.native_calls == dict.fromkeys(discovery.answers, 1)


def test_schema_bounds_defaults_and_required_parameters(discovery):
    schema = html_row(Registry(discovery.options)).input_schema
    validate = Draft202012Validator(schema).is_valid
    example = {"path": "scene/index.htm", "duration_ms": 1}
    assert schema["required"] == ["path", "duration_ms"]
    assert {
        k: v["default"] for k, v in schema["properties"].items() if "default" in v
    } == {"width": 1280, "height": 720, "fps": 30}
    assert validate(example) and validate(
        {**example, "height": 2, "fps": 1, "assets": []}
    )
    assert validate(
        {
            **example,
            "duration_ms": 60_000,
            "width": 3840,
            "fps": 60,
            "assets": ["s/" + "a" * 510],
        }
    )
    for extra in (
        {"duration_ms": 0},
        {"duration_ms": 60_001},
        {"duration_ms": 1.5},
        {"fps": 61},
        {"width": 1},
        {"height": 3842},
        {"height": 3},
        {"unknown": 1},
        {"assets": [""]},
        {"assets": ["a" * 513]},
        {"assets": ["x.css", "x.css"]},
        {"assets": list(map(str, range(65)))},
    ):
        assert not validate({**example, **extra}), extra


def test_disabled_provider_does_no_discovery(discovery):
    assert "html" in Settings(discovery.options.workspace).enabled
    row = html_row(Registry(replace(discovery.options, enabled=frozenset())))
    assert row.state == "Disabled" and "html" in row.hint
    assert not discovery.trials and not discovery.native_calls


@pytest.mark.parametrize("version", [None, "1.65.2"])
def test_missing_or_unqualified_package_keeps_existing_video_frame_ready(
    discovery, monkeypatch, version
):
    media, html = (
        next(p for p in declarations.builtins() if p.id == name)
        for name in ("media", "html")
    )
    media.tasks = [t for t in media.tasks if t.name == "video_frame"]
    monkeypatch.setattr(declarations, "builtins", lambda: [media, html])
    if version is None:
        discovery.packages.clear()
    else:
        discovery.packages["playwright"] = version
    options = replace(discovery.options, enabled=frozenset({"html", "media"}))
    runtime = Runtime(options)
    row = html_row(runtime.registry)
    assert row.state == "Needs setup" and row.hint == HTML_EXTRA_HINT
    assert set(runtime.registry.ready) == {"video_frame"} and not discovery.trials
    with pytest.raises(ToolError) as error:
        asyncio.run(
            runtime.call("html_render_video", {"path": "index.html", "duration_ms": 1})
        )
    assert error.value.code == "dependency_unavailable" and error.value.hint == row.hint


def test_unusable_configured_browser_does_not_fall_back_to_another(discovery):
    paths = {
        **discovery.options.engine_paths,
        "chromium": str(discovery.options.workspace / "absent"),
    }
    row = html_row(Registry(replace(discovery.options, engine_paths=paths)))
    assert row.state == "Needs setup" and row.hint == CHROMIUM_HINT
    assert not discovery.trials and not discovery.native_calls


def test_missing_posix_process_support_provides_setup_hint(discovery, monkeypatch):
    monkeypatch.setattr(declarations, "os", SimpleNamespace(name="posix"))
    discovery.packages.pop("psutil")
    assert html_row(Registry(discovery.options)).hint == HTML_EXTRA_HINT
    assert not discovery.trials


@pytest.mark.parametrize(
    ("failure", "hint"),
    [
        ("dependency_unavailable", HTML_EXTRA_HINT),
        ("browser_unavailable", CHROMIUM_HINT),
        ("timeout", CHROMIUM_HINT),
    ],
)
def test_damaged_driver_or_failed_browser_launch(discovery, monkeypatch, failure, hint):
    def fail(executable):
        raise ToolError(failure, "fixture")

    monkeypatch.setattr(declarations, "qualify_chromium", fail)
    row = html_row(Registry(discovery.options))
    assert row.state == "Needs setup" and row.hint == hint
    assert not discovery.native_calls


@pytest.mark.parametrize(
    ("engine", "table", "remaining", "capability"),
    [
        ("ffmpeg", "-demuxers", " D image2 files", "ffmpeg.demuxer.image2pipe"),
        ("ffmpeg", "-decoders", " V..... h264 H.264", "ffmpeg.decoder.png"),
        ("ffmpeg", "-encoders", " V..... h264_qsv H.264", "ffmpeg.encoder.libx264"),
        ("ffmpeg", "-muxers", " E mov MOV", "ffmpeg.muxer.mp4"),
        ("ffmpeg", "-filters", "", "ffmpeg.filter.scale"),
        (
            "ffmpeg",
            "-protocols",
            "Input:\nfile\nOutput:\nfile",
            "ffmpeg.input_protocol.pipe",
        ),
        (
            "ffmpeg",
            "-protocols",
            "Input:\nfile pipe\nOutput:\npipe",
            "ffmpeg.output_protocol.file",
        ),
        ("ffprobe", "-demuxers", " D wav WAV", "ffprobe.demuxer.mov"),
        ("ffprobe", "-decoders", "", "ffprobe.decoder.h264"),
        (
            "ffprobe",
            "-protocols",
            "Input:\npipe\nOutput:\nfile",
            "ffprobe.input_protocol.file",
        ),
        (
            "ffmpeg",
            "encoder=libx264",
            "Supported pixel formats: yuv420p10le",
            "ffmpeg.encoder.libx264.yuv420p",
        ),
    ],
)
def test_incomplete_media_builds_report_missing_capabilities(
    discovery, engine, table, remaining, capability
):
    discovery.answers[engine, table] = remaining
    registry = Registry(discovery.options)
    row = html_row(registry)
    assert row.state == "Needs setup" and capability in row.hint
    assert "html_render_video" not in registry.ready
