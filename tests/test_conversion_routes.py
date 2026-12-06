import asyncio
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from a_toolbox import registry as declarations
from a_toolbox.contracts import Product, ToolError
from a_toolbox.registry import Provider, Registry, Task
from a_toolbox.runtime import Runtime
from a_toolbox.server import create_server


def convert_fixture(operation, source, output, arguments, context):
    # Reopen the staged source and verify the signature before writing the requested format.
    if source.read_bytes() != b"example source":
        raise ToolError("invalid_file", "The fixture signature does not match.")
    target = arguments["target_format"]
    output.write_text(target, encoding="utf-8")
    return Product({"target_format": target}, "fixture", "1")


@pytest.fixture
def routed(settings, tmp_path, monkeypatch):
    from a_toolbox.routes import Route

    alpha = Route("raw", "alpha", ("raw", "r"), "a", "text/plain", "plain", "", "")
    beta = Route("raw", "beta", ("raw", "r"), "b", "text/html", "html", "", "")
    other = Route("other", "alpha", ("other",), "a", "text/plain", "plain", "", "")
    task = Task(
        "test_convert",
        "Convert",
        "Test formats",
        "RAW or OTHER",
        "A or B",
        routes=(alpha, beta, other),
    )
    provider = Provider("test", "test_conversion_routes:convert_fixture", [task])
    monkeypatch.setattr(declarations, "builtins", lambda: [provider])
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.resolve()))
    settings = replace(settings, enabled=frozenset({"test"}), workspace=tmp_path)
    (tmp_path / "sample.R").write_bytes(b"example source")
    (tmp_path / "sample.other").write_bytes(b"example source")
    return Runtime(settings)


def test_one_alias_selects_two_destinations_in_the_real_worker(routed):
    for target, suffix, mime in (
        ("alpha", "a", "text/plain"),
        ("beta", "b", "text/html"),
    ):
        answer = asyncio.run(
            routed.call("test_convert", {"path": "sample.R", "target_format": target})
        )
        output = routed.workspace.root / answer["output"]["path"]
        assert (
            output.name == f"sample.{suffix}" and answer["output"]["mime_type"] == mime
        )
        assert output.read_text() == answer["properties"]["target_format"] == target
    assert (routed.workspace.root / "sample.R").read_bytes() == b"example source"


@pytest.mark.parametrize(
    "arguments,code",
    [
        ({"path": "sample.other", "target_format": "beta"}, "unsupported_format"),
        ({"path": "sample.R", "target_format": "raw"}, "invalid_arguments"),
        ({"path": "sample.R"}, "invalid_arguments"),
        (
            {"path": "sample.R", "target_format": "alpha", "flags": "-test"},
            "invalid_arguments",
        ),
    ],
)
def test_unsupported_arguments_never_publish(routed, arguments, code):
    with pytest.raises(ToolError) as failure:
        asyncio.run(routed.call("test_convert", arguments))
    assert failure.value.code == code
    assert not list((routed.workspace.root / "exports").glob("[0-9a-f]*"))
    if arguments.get("target_format") == "raw":
        assert (
            "different" in str(failure.value).lower()
            or "different" in (failure.value.hint or "").lower()
        )


def test_bad_signature_reaches_worker_and_leaves_no_export(routed):
    (routed.workspace.root / "sample.R").write_bytes(b"wrong signature")
    with pytest.raises(ToolError) as failure:
        asyncio.run(
            routed.call("test_convert", {"path": "sample.R", "target_format": "beta"})
        )
    assert failure.value.code == "invalid_file"
    assert not list((routed.workspace.root / "exports").glob("[0-9a-f]*"))


def test_conflicting_declarations_reject_ambiguous_aliases_and_canonical_pairs():
    from a_toolbox.routes import Route

    route = Route("jpeg", "png", ("jpg", "jpeg"), "png", "image/png", "plain", "", "")
    for conflict in (
        replace(route, extensions=("jpe",)),
        replace(route, source="raw", extensions=("jpg",)),
    ):
        with pytest.raises(ValueError, match="(?i)(conflict|duplicate|ambiguous)"):
            Task(
                "convert",
                "Test",
                "Convert",
                "source",
                "target",
                routes=(route, conflict),
            )


def test_old_descriptor_cannot_opt_into_directed_routes(tmp_path):
    package = tmp_path / "example"
    package.mkdir()
    (package / "provider.json").write_text(
        json.dumps(
            {
                "api_major": 1,
                "handler": "example:run",
                "operations": [
                    {
                        "name": "example",
                        "title": "Example",
                        "description": "Count text",
                        "input_label": "Text",
                        "output_label": "Text",
                        "formats": {"txt": ["txt", "text/plain"]},
                        "routes": [],
                    }
                ],
            }
        )
    )
    ep = SimpleNamespace(
        name="example",
        value="example:provider",
        dist=SimpleNamespace(locate_file=lambda p: tmp_path / p),
    )
    with pytest.raises(ValueError, match="(?i)route"):
        declarations.read_extension(ep)


def media_registry(
    settings, monkeypatch, tmp_path, *, flac_encoder, wav_muxer=True, probe_mov=True
):
    audio = declarations.conversion_task("audio_convert")
    video = declarations.conversion_task("video_convert")
    media = Provider("media", "a_toolbox.providers.media:run", [audio, video])
    monkeypatch.setattr(declarations, "builtins", lambda: [media])
    # Keep configuration and dispatch real. These files stand in for two different builds.
    ffmpeg = tmp_path / "ffmpeg"
    ffprobe = tmp_path / "ffprobe"
    for path in (ffmpeg, ffprobe):
        path.touch()
        path.chmod(0o755)
    calls = Counter()

    def inspect(exe, *args):
        engine = Path(exe).name
        flag = args[-1]
        calls[engine, flag] += 1
        if engine == "ffprobe" and flag == "-demuxers" and not probe_mov:
            return " D   wav WAV\n D   flac FLAC\n"
        return {
            "-version": f"{engine} version test-build\n",
            "-decoders": " A....D pcm_s16le  PCM\n A....D flac  FLAC\n V..... h264  H.264\n A..... aac  AAC\n",
            "-encoders": " A....D pcm_s16le PCM\n"
            + (" A....D flac FLAC\n" if flac_encoder else ""),
            "-demuxers": " D   mov,mp4,m4a,3gp,3g2,mj2  QuickTime\n D   wav  WAV\n D   flac  FLAC\n",
            "-muxers": "  E  mov QuickTime\n  E  mp4 MP4\n  E  flac FLAC\n  E  s16le PCM\n"
            + ("  E  wav WAV\n" if wav_muxer else ""),
            "-filters": "",
        }[flag]

    monkeypatch.setattr(declarations, "probe", inspect)
    options = replace(
        settings,
        workspace=tmp_path,
        enabled=frozenset({"media"}),
        engine_paths={"ffmpeg": str(ffmpeg), "ffprobe": str(ffprobe)},
    )
    return Runtime(options), calls


def test_mcp_partial_readiness_schema_and_native_queries(
    settings, monkeypatch, tmp_path
):
    runtime, calls = media_registry(settings, monkeypatch, tmp_path, flac_encoder=False)
    (tmp_path / "recording.wav").touch()

    async def inspect():
        async with create_connected_server_and_client_session(
            create_server(runtime)
        ) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert set(tools) == {"toolbox_status", "audio_convert", "video_convert"}
            assert tools["audio_convert"].inputSchema["properties"]["target_format"][
                "enum"
            ] == ["wav"]
            assert set(
                tools["video_convert"].inputSchema["properties"]["target_format"][
                    "enum"
                ]
            ) == {"mp4", "mov"}
            inventory = (
                await client.call_tool("toolbox_status", {})
            ).structuredContent["tasks"]
            routes = {
                r["source"]: r
                for t in inventory
                if t["id"] == "audio_convert"
                for r in t["routes"]
            }
            assert (
                routes["wav"]["target"] == "flac"
                and routes["wav"]["state"] == "Needs setup"
            )
            assert "flac" in routes["wav"]["hint"] and routes["wav"]["hint"]
            assert (
                routes["flac"]["state"] == "Ready"
                and routes["flac"]["mime_type"] == "audio/wav"
            )
            rejected = await client.call_tool(
                "audio_convert", {"path": "recording.wav", "target_format": "flac"}
            )
            assert (
                rejected.isError
                and rejected.structuredContent["error"]["code"]
                == "dependency_unavailable"
            )
            for _ in range(2):
                await client.list_tools()
                await client.call_tool("toolbox_status", {})

    asyncio.run(inspect())
    assert (
        calls["ffmpeg", "-demuxers"]
        == calls["ffmpeg", "-muxers"]
        == calls["ffprobe", "-demuxers"]
        == 1
    )
    assert all(count == 1 for count in calls.values())


def test_unavailable_audio_conversions_report_setup_for_the_requested_direction(
    settings, monkeypatch, tmp_path
):
    runtime, _ = media_registry(
        settings, monkeypatch, tmp_path, flac_encoder=False, wav_muxer=False
    )

    async def inspect():
        async with create_connected_server_and_client_session(
            create_server(runtime)
        ) as client:
            assert "audio_convert" not in {
                t.name for t in (await client.list_tools()).tools
            }
            tasks = (await client.call_tool("toolbox_status", {})).structuredContent[
                "tasks"
            ]
            audio = next(t for t in tasks if t["id"] == "audio_convert")
            assert audio["state"] == "Needs setup"
            routes = {r["source"]: r for r in audio["routes"]}
            for source, target, needed, unrelated in (
                ("flac", "wav", "ffmpeg.muxer.wav", "ffmpeg.encoder.flac"),
                ("wav", "flac", "ffmpeg.encoder.flac", "ffmpeg.muxer.wav"),
            ):
                name = f"interview.{source.upper()}"
                (tmp_path / name).touch()
                response = await client.call_tool(
                    "audio_convert", {"path": name, "target_format": target}
                )
                error = response.structuredContent["error"]
                assert response.isError and error["code"] == "dependency_unavailable"
                assert needed in error["hint"] and unrelated not in error["hint"]
                assert error["hint"] == routes[source]["hint"]
            assert "toolbox_status" in audio["hint"]
            incomplete = await client.call_tool("audio_convert", {})
            assert incomplete.structuredContent["error"]["hint"] == audio["hint"]
            assert not (tmp_path / "exports").exists()

    asyncio.run(inspect())


def test_restricted_ffprobe_build_only_hides_routes_it_cannot_inspect(
    settings, monkeypatch, tmp_path
):
    runtime, _ = media_registry(
        settings, monkeypatch, tmp_path, flac_encoder=True, probe_mov=False
    )
    assert set(runtime.registry.ready) == {"audio_convert"}
    video = next(r for r in runtime.registry.rows if r.task.name == "video_convert")
    assert video.state == "Needs setup"
    assert all(r["hint"] == video.hint for r in video.public()["routes"])
    assert all(
        r["state"] == "Needs setup" and "ffprobe" in r["hint"]
        for r in video.public()["routes"]
    )


def test_image_options_are_bounded_and_apply_only_to_jpeg(
    settings, monkeypatch, tmp_path
):
    task = declarations.conversion_task("image_convert")
    provider = Provider("image", "a_toolbox.providers.image:run", [task])
    monkeypatch.setattr(declarations, "builtins", lambda: [provider])
    runtime = Runtime(
        replace(settings, workspace=tmp_path, enabled=frozenset({"image"}))
    )
    (tmp_path / "photo.JPEG").touch()
    (tmp_path / "graphic.png").touch()
    for source, target, color in (
        ("photo.JPEG", "png", "#123456"),
        ("graphic.png", "jpeg", "red"),
        ("graphic.png", "jpeg", "#123456\n"),
    ):
        with pytest.raises(ToolError) as failure:
            asyncio.run(
                runtime.call(
                    "image_convert",
                    {"path": source, "target_format": target, "background": color},
                )
            )
        assert failure.value.code == "invalid_arguments"
    routes = runtime.registry.ready["image_convert"].public()["routes"]
    assert {(r["source"], r["target"], r["suffix"]) for r in routes} == {
        ("jpeg", "png", "png"),
        ("png", "jpeg", "jpg"),
    }
    assert set(next(r["extensions"] for r in routes if r["source"] == "jpeg")) == {
        "jpg",
        "jpeg",
    }
    assert not (tmp_path / "exports").exists()


def test_missing_pillow_jpeg_writer_preserves_jpeg_ingestion(
    settings, monkeypatch, tmp_path
):
    # Model a reduced installation in the same isolated interpreter used for discovery.
    (tmp_path / "sitecustomize.py").write_text(
        "from PIL import Image\nImage.init()\nImage.SAVE.pop('JPEG', None)\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    task = declarations.conversion_task("image_convert")
    provider = Provider("image", "a_toolbox.providers.image:run", [task])
    monkeypatch.setattr(declarations, "builtins", lambda: [provider])
    registry = Registry(replace(settings, enabled=frozenset({"image"})))
    image = registry.ready["image_convert"]
    assert image.input_schema["properties"]["target_format"]["enum"] == ["png"]
    assert {r["target"]: r["state"] for r in image.public()["routes"]} == {
        "png": "Ready",
        "jpeg": "Needs setup",
    }


def test_writer_reads_individual_import_and_export_flags(
    settings, monkeypatch, tmp_path
):
    program = tmp_path / "program"
    registry_dir = tmp_path / "share/registry"
    program.mkdir()
    registry_dir.mkdir(parents=True)
    exe = program / "soffice"
    exe.touch()
    exe.chmod(0o755)
    config = registry_dir / "writer.xcd"
    partial = """<oor:data xmlns:oor="http://openoffice.org/2001/registry">
    <oor:component-data oor:name="Filter" oor:package="org.openoffice.TypeDetection"><node oor:name="Filters">
    <node oor:name="writer8"><prop oor:name="Flags"><value>IMPORT EXPORT</value></prop></node>
    <node oor:name="Office Open XML Text"><prop oor:name="Flags"><value>IMPORT ALIEN</value></prop></node>
    </node></oor:component-data></oor:data>"""
    config.write_text(partial)
    converter = declarations.conversion_task("document_convert")
    docs = next(p for p in declarations.builtins() if p.id == "documents")
    docs.tasks = [t for t in docs.tasks if t.name != converter.name] + [converter]
    monkeypatch.setattr(declarations, "builtins", lambda: [docs])
    options = replace(
        settings,
        workspace=tmp_path,
        enabled=frozenset({"documents"}),
        engine_paths={"soffice": str(exe)},
    )

    def version_only(executable, *args):
        assert args[-1] == "--version"
        return "LibreOffice 26.8 fixture-build"

    monkeypatch.setattr(declarations, "probe", version_only)
    calls = []

    def fixture_outcomes(executable, directions):
        calls.append(directions)
        capabilities = set()
        if ("docx", "odt") in directions:
            capabilities.update(
                {"writer.import.Office Open XML Text", "writer.export.writer8"}
            )
        if ("odt", "docx") in directions and exe.stat().st_size:
            capabilities.update(
                {"writer.import.writer8", "writer.export.Office Open XML Text"}
            )
        return capabilities

    monkeypatch.setattr("a_toolbox.capabilities.qualify_writer", fixture_outcomes)
    monkeypatch.setattr("a_toolbox.capabilities.monotonic", lambda: 299.9)
    initial = Registry(options)
    assert "document_to_pdf" in initial.ready
    routes = {
        r["target"]: r for r in initial.ready["document_convert"].public()["routes"]
    }
    assert (
        routes["odt"]["state"] == "Ready" and routes["docx"]["state"] == "Needs setup"
    )
    assert "Office Open XML Text" in routes["docx"]["hint"]
    assert calls == [(("docx", "odt"),)]
    config.write_text(partial.replace("IMPORT ALIEN", "IMPORT EXPORT ALIEN"))
    # The installed table claims both exports. Only the successful native trial is published.
    assert Registry(options).ready["document_convert"].input_schema["properties"][
        "target_format"
    ]["enum"] == ["odt"]
    assert calls[-1] == (("docx", "odt"), ("odt", "docx"))
    monkeypatch.setattr("a_toolbox.capabilities.monotonic", lambda: 300.1)
    Registry(options)
    assert len(calls) == 2
    # The same public version string can refer to a repaired/replaced binary.
    exe.write_bytes(b"repaired")
    assert Registry(options).ready["document_convert"].input_schema["properties"][
        "target_format"
    ]["enum"] == ["docx", "odt"]
    assert len(calls) == 3


def test_writer_trial_rejects_a_corrupt_export_with_the_fixture_text(
    tmp_path, monkeypatch
):
    from zipfile import ZipFile

    from a_toolbox import writer_probe
    from a_toolbox.contracts import WorkerContext

    source, output = tmp_path / "sample.docx", tmp_path / "sample.odt"
    writer_probe.write_sample(source, "docx")

    def broken_export(*args, **kwargs):
        with ZipFile(output, "w") as package:
            package.writestr("content.xml", "<broken>" + writer_probe.MARKER)

    monkeypatch.setattr(writer_probe.subprocess, "run", broken_export)
    context = WorkerContext(
        {"soffice": "soffice"}, {}, 1, 1024 * 1024, str(tmp_path / "profile")
    )
    with pytest.raises(ToolError) as failure:
        writer_probe.try_filters("probe", source, output, {}, context)
    assert failure.value.code == "invalid_output"


@pytest.mark.parametrize(
    ("target", "kind"),
    [
        ("odt", "spreadsheet"),
        ("odt", "wrong-mime"),
        ("odt", "spreadsheet-body"),
        ("docx", "template"),
        ("docx", "macro-enabled"),
        ("docx", "table-only"),
    ],
)
def test_writer_trial_checks_the_document_type_and_original_body_paragraph(
    tmp_path, monkeypatch, target, kind
):
    from zipfile import ZipFile

    from a_toolbox import writer_probe
    from a_toolbox.contracts import WorkerContext

    source = tmp_path / ("sample.docx" if target == "odt" else "sample.odt")
    output = tmp_path / f"sample.{target}"
    marker = "A-Toolbox filter check"

    def other_document(*args, **kwargs):
        with ZipFile(output, "w") as package:
            if target == "odt":
                mime = "application/vnd.oasis.opendocument." + (
                    "spreadsheet" if kind in {"spreadsheet", "wrong-mime"} else "text"
                )
                package.writestr("mimetype", mime)
                package.writestr(
                    "META-INF/manifest.xml",
                    f'''
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">
<manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>''',
                )
                paragraph = f"<text:p>{marker}</text:p>"
                if kind == "wrong-mime":
                    body = f"<office:text>{paragraph}</office:text>"
                else:
                    body = (
                        f'<office:spreadsheet><table:table table:name="Sheet1"><table:table-row>'
                        f'<table:table-cell office:value-type="string">{paragraph}</table:table-cell>'
                        "</table:table-row></table:table></office:spreadsheet>"
                    )
                package.writestr(
                    "content.xml",
                    f"""
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
<office:body>{body}</office:body></office:document-content>""",
                )
            else:
                types = {
                    "template": "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
                    "macro-enabled": "application/vnd.ms-word.document.macroEnabled.main+xml",
                    "table-only": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
                }
                package.writestr(
                    "[Content_Types].xml",
                    f'''
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Override PartName="/word/document.xml" ContentType="{types[kind]}"/></Types>''',
                )
                paragraph = f"<w:p><w:r><w:t>{marker}</w:t></w:r></w:p>"
                if kind == "table-only":
                    paragraph = f"<w:tbl><w:tr><w:tc>{paragraph}</w:tc></w:tr></w:tbl>"
                package.writestr(
                    "word/document.xml",
                    f"""
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body>{paragraph}</w:body></w:document>""",
                )

    monkeypatch.setattr(writer_probe.subprocess, "run", other_document)
    context = WorkerContext(
        {"soffice": "soffice"}, {}, 1, 1024 * 1024, str(tmp_path / "profile")
    )
    with pytest.raises(ToolError) as failure:
        writer_probe.try_filters("probe", source, output, {}, context)
    assert failure.value.code == "invalid_output"


def test_writer_named_filter_trials_reopen_both_native_packages(settings):
    from a_toolbox.capabilities import qualify_writer

    exe = settings.executable("soffice")
    if not exe:
        pytest.skip("Writer is not installed.")
    assert qualify_writer(exe, (("docx", "odt"), ("odt", "docx"))) == {
        "writer.import.writer8",
        "writer.export.writer8",
        "writer.import.Office Open XML Text",
        "writer.export.Office Open XML Text",
    }
