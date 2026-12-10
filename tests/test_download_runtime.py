import asyncio
import shutil
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from a_toolbox import registry as declarations
from a_toolbox.config import Limits, Settings
from a_toolbox.contracts import RESULT_SCHEMA, Product, ToolError
from a_toolbox.registry import Registry, Row, builtins
from a_toolbox.runtime import Runtime
from a_toolbox.video_urls import youtube_url
from a_toolbox.workspace import STAGING

VIDEO_ID = "YE7VzlLtp-4"
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
FIXTURE = Path(__file__).parent / "fixtures" / "assets" / "numbered.mp4"


@pytest.mark.parametrize(
    "url",
    [
        CANONICAL,
        f"https://youtube.com/watch?v={VIDEO_ID}&t=81s",
        f"HTTPS://WWW.YOUTUBE.COM/watch?feature=share&v={VIDEO_ID}",
        f"https://m.youtube.com/shorts/{VIDEO_ID}?si=share123",
        f"https://youtu.be/{VIDEO_ID}?utm_source=Example&utm_medium=email#t=2m",
    ],
)
def test_youtube_url_keeps_only_the_video_id(url):
    assert youtube_url(url) == CANONICAL


@pytest.mark.parametrize(
    "url",
    [
        None,
        1,
        "",
        VIDEO_ID,
        f"//www.youtube.com/watch?v={VIDEO_ID}",
        f"http://www.youtube.com/watch?v={VIDEO_ID}",
        f"https://notyoutube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com.example/watch?v={VIDEO_ID}",
        f"https://example@youtube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com@localhost/watch?v={VIDEO_ID}",
        f"https://youtu.be:443/{VIDEO_ID}",
        f"https://youtu.be:/{VIDEO_ID}",
        f"https://youtu.be./{VIDEO_ID}",
        f"https://[broken/{VIDEO_ID}",
        f"https://youtu.be\\@other.example/{VIDEO_ID}",
        f"\thttps://youtu.be/{VIDEO_ID}",
        f"https://you\ntu.be/{VIDEO_ID}",
        CANONICAL + "\r",
        CANONICAL + "\x00",
        CANONICAL + "&feature=share%0d%0a",
        CANONICAL + "&si=%C2%85",
        CANONICAL + "&t=%",
        CANONICAL + "&t=%ff",
        CANONICAL + "&list=PL123",
        CANONICAL + "&%6cist=",
        CANONICAL + "&index=2",
        CANONICAL + "&v=" + VIDEO_ID,
        f"https://youtu.be/{VIDEO_ID}?v={VIDEO_ID}",
        f"https://www.youtube.com/shorts/{VIDEO_ID}?list=PL123",
        f"https://www.youtube.com/live/{VIDEO_ID}",
        f"https://www.youtube.com/playlist?list={VIDEO_ID}",
        f"https://www.youtube.com/watch#v={VIDEO_ID}",
        "https://www.youtube.com/watch?v=short",
        f"https://youtu.be/{VIDEO_ID}/extra",
        f"https://youtu.be/%2e%2e/{VIDEO_ID}",
        CANONICAL + "&si=" + "a" * 2048,
    ],
)
def test_invalid_video_url_is_rejected_without_echoing_it(url):
    with pytest.raises(ToolError) as failure:
        youtube_url(url)
    assert failure.value.code == "invalid_arguments"
    assert "https://" not in failure.value.message


def test_url_limit_accepts_exactly_2048_characters():
    prefix = CANONICAL + "&si="
    link = prefix + "a" * (2048 - len(prefix))
    assert youtube_url(link) == CANONICAL
    with pytest.raises(ToolError) as failure:
        youtube_url(link + "a")
    assert failure.value.code == "invalid_arguments"


def fixture_download(operation, source, output, arguments, context):
    """Runs inside the real worker so schema, staging and publication stay in scope."""
    assert operation == "video_download" and source is None
    assert not list(output.parent.parent.glob("input*"))
    if arguments == {"url": "https://www.youtube.com/watch?v=pause_video"}:
        scratch = output.parent / ".deno" / "cache"
        scratch.mkdir(parents=True)
        (scratch / "partial").write_bytes(b"partial fixture work")
        time.sleep(60)
    assert arguments == {"url": CANONICAL}
    shutil.copyfile(FIXTURE, output)
    return Product({"download_limit": context.max_download_bytes}, "fixture", "1")


@pytest.fixture
def download(tmp_path, monkeypatch):
    # Only replace the transfer handler. The public URL declaration, worker process,
    # supervisor, limits, and workspace are the same ones used by the real download.
    provider = next(provider for provider in builtins() if provider.id == "download")
    provider = replace(provider, handler="test_download_runtime:fixture_download")
    row = Row(provider, provider.tasks[0], "Ready", "")
    registry = SimpleNamespace(
        ready={"video_download": row}, rows=[row], engines={}, versions={}
    )
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.resolve()))
    return Runtime(
        Settings(
            tmp_path, limits=Limits(timeout_seconds=10, max_download_bytes=123456)
        ),
        registry,
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"path": "clip.url"},
        {"url": CANONICAL, "path": "also-a-file"},
        {"url": CANONICAL, "cookies": "sensitive"},
        {"url": "sensitive" * 300},
        {"url": f"https://youtu.be/{VIDEO_ID}?list=example"},
    ],
)
def test_invalid_download_arguments_never_start_a_job(download, arguments):
    with pytest.raises(ToolError) as failure:
        asyncio.run(download.call("video_download", arguments))
    assert failure.value.code == "invalid_arguments"
    assert "sensitive" not in failure.value.message
    assert not (download.workspace.root / "exports").exists()


def test_file_declarations_keep_the_v1_contract():
    task = declarations.Task(
        "video_download",
        "File test",
        "Read a file.",
        "A file",
        "MP4",
        {"url": ("mp4", "video/mp4")},
    )
    assert task.source_key == "path"
    assert task.input_schema["required"] == ["path"]
    assert task.output_schema is RESULT_SCHEMA
    assert task.output_schema["properties"]["source"]["required"] == ["path"]
    with pytest.raises(TypeError):
        declarations.Task(**vars(task), source_key="url")


def test_download_publishes_an_ordinary_file_with_its_canonical_source(download):
    root = download.workspace.root
    result = asyncio.run(
        download.call(
            "video_download", {"url": f"https://youtu.be/{VIDEO_ID}?si=token"}
        )
    )
    output = root / result["output"]["path"]
    assert result["source"] == {"url": CANONICAL}
    assert result["operation"] == "video_download"
    assert output.name == f"youtube-{VIDEO_ID}.mp4"
    assert output.parent.parent == root / "exports"
    assert output.read_bytes() == FIXTURE.read_bytes()
    assert result["output"]["bytes"] == output.stat().st_size
    assert result["output"]["mime_type"] == "video/mp4"
    assert result["engine"] == {"name": "fixture", "version": "1"}
    assert result["properties"] == {"download_limit": 123456}
    assert not list((root / "exports" / STAGING).glob("[0-9a-f]*"))


def test_mcp_download_result_chains_directly_into_video_frame(download, registry):
    from mcp.shared.memory import create_connected_server_and_client_session

    from a_toolbox.server import create_server

    frame = next(row for row in registry.rows if row.task.name == "video_frame")
    if frame.state != "Ready":
        pytest.skip(frame.hint)
    download.registry.ready["video_frame"] = frame
    download.registry.rows.append(frame)
    download.registry.engines = registry.engines
    download.registry.versions = registry.versions

    async def check():
        async with create_connected_server_and_client_session(
            create_server(download)
        ) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            tool = tools["video_download"]
            assert (
                tool.inputSchema["required"]
                == list(tool.inputSchema["properties"])
                == ["url"]
            )
            assert tool.inputSchema["properties"]["url"]["maxLength"] == 2048
            assert tool.inputSchema["additionalProperties"] is False
            assert tool.outputSchema["properties"]["source"]["required"] == ["url"]
            assert tools["video_frame"].outputSchema["properties"]["source"][
                "required"
            ] == ["path"]
            first = await client.call_tool("video_download", {"url": CANONICAL})
            assert not first.isError
            assert first.structuredContent["source"] == {"url": CANONICAL}
            path = first.structuredContent["output"]["path"]
            second = await client.call_tool("video_frame", {"path": path, "time_ms": 0})
            assert not second.isError
            assert second.structuredContent["source"] == {"path": path}
            frame_path = (
                download.workspace.root / second.structuredContent["output"]["path"]
            )
            assert frame_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    asyncio.run(check())


@pytest.mark.parametrize("reason", ["cancel", "timeout", "size_limit"])
def test_interrupted_url_job_removes_nested_partials_and_allows_retry(download, reason):
    options = download.settings
    if reason == "timeout":
        options = replace(options, limits=replace(options.limits, timeout_seconds=0.2))
    elif reason == "size_limit":
        options = replace(options, limits=replace(options.limits, max_output_bytes=10))
    runtime = Runtime(options, download.registry)
    root = options.workspace / "exports"

    async def check():
        job = asyncio.create_task(
            runtime.call("video_download", {"url": "https://youtu.be/pause_video"})
        )
        if reason == "cancel":
            async with asyncio.timeout(8):
                while not list((root / STAGING).glob("*/output/.deno/cache/partial")):
                    await asyncio.sleep(0.025)
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
        else:
            with pytest.raises(ToolError) as failure:
                await job
            assert failure.value.code == reason
        assert not list((root / STAGING).glob("[0-9a-f]*"))
        assert not list(root.glob("[0-9a-f]*"))
        runtime.settings = download.settings
        retry = await runtime.call("video_download", {"url": CANONICAL})
        assert (
            options.workspace / retry["output"]["path"]
        ).read_bytes() == FIXTURE.read_bytes()

    asyncio.run(check())


@pytest.fixture
def discovery(tmp_path, monkeypatch):
    paths = {}
    for name in ("deno", "ffmpeg", "ffprobe"):
        path = tmp_path / name
        path.touch()
        path.chmod(0o755)
        paths[name] = str(path)
    settings = Settings(
        tmp_path,
        enabled=frozenset({"download"}),
        engine_paths=paths,
        download_sites=frozenset({"youtube"}),
    )
    versions = {"yt-dlp": "2026.12.6", "yt-dlp-ejs": "0.9.0"}
    probes = {
        ("deno", "--version"): "deno 2.3.0 (stable, release)\nv8 13.5\n",
        ("ffmpeg", "-version"): "ffmpeg version fixture",
        ("ffprobe", "-version"): "ffprobe version fixture",
        ("ffmpeg", "-demuxers"): " D mov,mp4,m4a MOV",
        ("ffprobe", "-demuxers"): " D mov,mp4,m4a MOV",
        ("ffmpeg", "-decoders"): " V..... h264 H.264\n A..... aac AAC",
        ("ffmpeg", "-muxers"): " E null Null",
        (
            "ffmpeg",
            "-encoders",
        ): " V..... wrapped_avframe AVFrame\n A..... pcm_s16le PCM",
        ("ffmpeg", "-filters"): "\n".join(
            f" .. {name} filter"
            for name in (
                "buffer",
                "null",
                "buffersink",
                "abuffer",
                "anull",
                "aresample",
                "aformat",
                "abuffersink",
            )
        ),
        ("ffmpeg", "-protocols"): "Input:\n  file\nOutput:\n  pipe\n",
        ("ffprobe", "-protocols"): "Input:\n  file\nOutput:\n",
    }
    calls = []
    version = declarations.metadata.version

    def package_version(name):
        if name in ("yt-dlp", "yt-dlp-ejs"):
            if name not in versions:
                raise declarations.metadata.PackageNotFoundError(name)
            return versions[name]
        return version(name)

    def native_probe(executable, *args):
        key = Path(executable).name, args[-1]
        calls.append(key)
        return probes[key]

    monkeypatch.setattr(declarations.metadata, "entry_points", lambda **kwargs: [])
    monkeypatch.setattr(declarations.metadata, "version", package_version)
    monkeypatch.setattr(declarations, "check_handler", lambda *args, **kwargs: None)
    monkeypatch.setattr(declarations, "probe", native_probe)
    return settings, versions, probes, calls


def test_qualified_and_disabled_download_discovery_uses_only_local_tools(discovery):
    options, versions, probes, calls = discovery
    assert "download" in Settings(options.workspace).enabled
    assert Limits().max_download_bytes == 160 * 1024 * 1024
    disabled = Registry(replace(options, enabled=frozenset()))
    assert (
        next(r.state for r in disabled.rows if r.provider.id == "download")
        == "Disabled"
    )
    assert not calls
    registry = Registry(options)
    assert set(registry.ready) == {"video_download"}
    assert registry.status()["engines"] == {
        **versions,
        "ffmpeg": "fixture",
        "ffprobe": "fixture",
        "deno": "2.3.0",
    }
    assert set(calls) == probes.keys()


def test_site_readiness_uses_only_the_engines_needed_by_each_site(discovery):
    options, _, probes, _ = discovery
    paths = {**options.engine_paths, "deno": str(options.workspace / "absent")}
    options = replace(
        options,
        download_sites=frozenset({"youtube", "bilibili", "facebook"}),
        engine_paths=paths,
    )
    row = Registry(options).ready["video_download"]
    sites = {s["id"]: s for s in row.public()["sites"]}
    assert (
        sites["youtube"]["state"] == "Needs setup"
        and "Deno" in sites["youtube"]["hint"]
    )
    assert sites["facebook"]["state"] == "Ready"
    assert (
        sites["bilibili"]["state"] == "Needs setup"
        and "mp4" in sites["bilibili"]["hint"]
    )
    probes["ffmpeg", "-muxers"] += "\n E mp4 MP4"
    probes["ffmpeg", "-protocols"] += "  file\n"
    row = Registry(replace(options, download_sites=frozenset({"bilibili"}))).ready[
        "video_download"
    ]
    assert row.public()["sites"][0]["state"] == "Ready"


def test_operator_site_selection_precedes_any_job(download):
    download.settings = replace(
        download.settings, download_sites=frozenset({"youtube"})
    )
    with pytest.raises(ToolError) as error:
        asyncio.run(
            download.call(
                "video_download", {"url": "https://www.facebook.com/reel/123/"}
            )
        )
    assert error.value.code == "unsupported_url"
    assert not (download.workspace.root / "exports").exists()


def test_zero_padded_calendar_version_from_the_official_wheel_is_ready(discovery):
    options, versions, _, _ = discovery
    versions["yt-dlp"] = "2026.12.06"
    registry = Registry(options)
    assert set(registry.ready) == {"video_download"}
    assert registry.status()["engines"]["yt-dlp"] == "2026.12.06"


def test_missing_aac_resampler_withholds_download_even_with_both_decoders(discovery):
    options, _, probes, _ = discovery
    filters = probes["ffmpeg", "-filters"].splitlines()
    probes["ffmpeg", "-filters"] = "\n".join(
        line for line in filters if " aresample " not in line
    )
    registry = Registry(options)
    row = next(r for r in registry.rows if r.provider.id == "download")
    assert row.state == "Needs setup" and "video_download" not in registry.ready
    assert (
        row.hint
        == "Install a build with the following capabilities: ffmpeg.filter.aresample."
    )


@pytest.mark.parametrize("package", ["yt-dlp", "yt-dlp-ejs"])
@pytest.mark.parametrize("version", [None, "0.1", "2026.12.07", "2026.12.06rc1"])
def test_missing_or_mismatched_download_extra_needs_setup(discovery, package, version):
    options, versions, _, probes = discovery
    if version is None:
        del versions[package]
    else:
        versions[package] = version
    registry = Registry(options)
    row = next(r for r in registry.rows if r.provider.id == "download")
    assert row.state == "Needs setup" and row.hint == declarations.DOWNLOAD_EXTRA_HINT
    assert not registry.ready and not probes
    with pytest.raises(ToolError) as failure:
        asyncio.run(
            Runtime(options, registry).call("video_download", {"url": CANONICAL})
        )
    assert failure.value.code == "dependency_unavailable"


def test_damaged_solver_package_and_missing_deno_have_their_own_setup_hints(
    discovery, monkeypatch
):
    options, _, _, calls = discovery
    with monkeypatch.context() as patch:

        def broken_solver(provider, handler, *, run_probe):
            assert (
                handler == "a_toolbox.providers.video_download:check_runtime"
                and run_probe
            )
            return ("Needs setup", "invalid package")

        patch.setattr(declarations, "check_handler", broken_solver)
        row = next(r for r in Registry(options).rows if r.provider.id == "download")
        assert (
            row.state == "Needs setup" and row.hint == declarations.DOWNLOAD_EXTRA_HINT
        )
    paths = {**options.engine_paths, "deno": str(options.workspace / "absent")}
    row = next(
        r
        for r in Registry(replace(options, engine_paths=paths)).rows
        if r.provider.id == "download"
    )
    assert row.state == "Needs setup" and row.hint == declarations.DENO_HINT
    assert not calls


@pytest.mark.parametrize(
    "engine,flag,answer,hint",
    [
        ("deno", "--version", "deno 2.2.9 (stable, release)", declarations.DENO_HINT),
        ("deno", "--version", "different 3.0.0", declarations.DENO_HINT),
        ("ffmpeg", "-version", "different 3.0.0", "working ffmpeg"),
        ("ffprobe", "-demuxers", " D wav WAV", "ffprobe.demuxer.mov"),
        ("ffmpeg", "-decoders", " V..... h264 H.264", "ffmpeg.decoder.aac"),
        (
            "ffmpeg",
            "-encoders",
            " A..... pcm_s16le PCM",
            "ffmpeg.encoder.wrapped_avframe",
        ),
        ("ffmpeg", "-muxers", " E mp4 MP4", "ffmpeg.muxer.null"),
        (
            "ffprobe",
            "-protocols",
            "Input:\n pipe\nOutput:\n file\n",
            "ffprobe.input_protocol.file",
        ),
        (
            "ffmpeg",
            "-protocols",
            "Input:\n file\n pipe\nOutput:\n file\n",
            "ffmpeg.output_protocol.pipe",
        ),
    ],
)
def test_unqualified_native_dependency_hides_one_download_task(
    discovery, engine, flag, answer, hint
):
    settings, _, probes, _ = discovery
    probes[engine, flag] = answer
    registry = Registry(settings)
    row = next(r for r in registry.rows if r.provider.id == "download")
    assert row.state == "Needs setup" and hint in row.hint
    assert not registry.ready
