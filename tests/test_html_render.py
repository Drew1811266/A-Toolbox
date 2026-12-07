import base64
import io
import subprocess
from dataclasses import replace

import pytest
from conftest import require
from PIL import Image

from a_toolbox.contracts import ToolError, WorkerContext


@pytest.fixture
def engines(service):
    require(service, "html_render_video")
    return WorkerContext(
        service.registry.engines, service.registry.versions, 8_294_400, 16 * 1024 * 1024
    )


def render(tmp_path, source, context, **options):
    from a_toolbox.providers.html_render import run

    scene = tmp_path / "input.html"
    scene.write_bytes(source.encode() if isinstance(source, str) else source)
    return run(
        "html_render_video",
        scene,
        tmp_path / "export.mp4",
        {"width": 96, "height": 48, "fps": 3, "duration_ms": 950, **options},
        context,
    )


def test_seeks_css_web_animations_and_canvas_on_the_same_frame(tmp_path, engines):
    folder = tmp_path / "assets" / "local art"
    folder.mkdir(parents=True)
    (folder / "timing.css").write_text(
        """
        * { margin: 0; } body { background: black; }
        .lane { width: 8px; height: 16px; background: white; }
        #css { animation: move 1s linear 100ms both; }
        @keyframes move { from { transform: translateX(0); } to { transform: translateX(60px); } }
    """,
        encoding="utf-8",
    )
    (folder / "scene.js").write_text(
        """
        const player = document.querySelector('#waapi').animate(
            [{transform:'translateX(0)'},{transform:'translateX(60px)'}],
            {duration:1000,fill:'both'}
        );
        player.playbackRate = 2;
        window.renderFrame = async (ms) => {
            await Promise.resolve();
            const ctx = document.querySelector('canvas').getContext('2d');
            ctx.clearRect(0, 0, 96, 16);
            ctx.fillStyle = 'white';
            ctx.fillRect(Math.round(ms * 0.06), 0, 8, 16);
        };
    """,
        encoding="utf-8",
    )
    product = render(
        tmp_path,
        """<!doctype html>
        <link rel="stylesheet" href="local%20art/timing.css">
        <div class="lane" id="css"></div><div class="lane" id="waapi"></div>
        <canvas width="96" height="16"></canvas><script src="local%20art/scene.js"></script>
    """,
        engines,
        assets=["local art/timing.css", "local art/scene.js"],
    )
    assert product.properties == {
        "width_px": 96,
        "height_px": 48,
        "fps": 3,
        "frame_count": 3,
        "duration_ms": 1000,
        "video_codec": "h264",
        "audio_codec": None,
    }
    assert_markers(tmp_path, engines, [(0, 0, 0), (14, 40, 20), (34, 60, 40)])


def assert_markers(tmp_path, engines, positions):
    pixels = subprocess.check_output(
        [
            engines.engines["ffmpeg"],
            "-v",
            "error",
            "-i",
            tmp_path / "export.mp4",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "pipe:1",
        ],
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
    assert len(pixels) == len(positions) * 96 * 48
    for frame, expected_x in enumerate(positions):
        for y, left in zip((8, 24, 40), expected_x, strict=True):
            start = (frame * 48 + y) * 96
            row = pixels[start : start + 96]
            assert [x for x, value in enumerate(row) if value > 128] == list(
                range(left, left + 8)
            )


def test_preserves_shadow_css_and_author_changes_to_waapi_players(tmp_path, engines):
    render(
        tmp_path,
        """<!doctype html>
      <style>
        body {margin:0;background:black}
        .lane {width:8px;height:16px;background:white}
      </style>
      <section><template shadowrootmode="open"><style>
        div {width:8px;height:16px;background:white;animation:move 1s linear both}
        @keyframes move {from {transform:translateX(0)} to {transform:translateX(60px)}}
      </style><div></div></template></section>
      <div class="lane" id="stop"></div><div class="lane" id="seek"></div>
      <script>
        const players = Array.from(document.querySelectorAll('.lane'), element =>
          element.animate([{transform:'translateX(0)'},{transform:'translateX(60px)'}],
                          {duration:1000, fill:'both'}));
        window.renderFrame = t => {
          if (t === 250) { players[0].pause(); players[1].playbackRate = 2; }
          if (t === 500) { players[0].play(); players[1].currentTime = 100; }
        };
      </script>""",
        engines,
        fps=4,
        duration_ms=1000,
    )
    assert_markers(
        tmp_path, engines, [(0, 0, 0), (15, 15, 15), (30, 15, 6), (45, 30, 36)]
    )


@pytest.mark.parametrize(
    ("markup", "code"),
    [
        ('<link rel="stylesheet" href="missing.css">', "unsupported_format"),
        ('<img src="https://example.invalid/logo.png">', "unsupported_format"),
        (
            '<script>new WebSocket("wss://example.invalid/")</script>',
            "unsupported_format",
        ),
        (
            '<script>navigator.serviceWorker.register("background.js")</script>',
            "unsupported_format",
        ),
        ("<audio controls></audio>", "unsupported_format"),
        (
            '<script>window.renderFrame = () => { throw Error("scene error"); }</script>',
            "invalid_file",
        ),
    ],
)
def test_reports_incomplete_or_unsupported_scene(tmp_path, engines, markup, code):
    with pytest.raises(ToolError) as caught:
        render(tmp_path, markup, engines, duration_ms=1)
    assert caught.value.code == code


def test_invalid_utf8_is_reported_before_launching_an_engine(tmp_path):
    with pytest.raises(ToolError) as caught:
        render(tmp_path, b"<body>\xff</body>", WorkerContext({}, {}, 10_000, 10_000))
    assert caught.value.code == "invalid_file"


def test_refuses_a_declarative_closed_shadow_root_during_preflight(tmp_path):
    from a_toolbox.providers.html_render import Scene

    source = tmp_path / "input.html"
    source.write_text(
        '<section><TEMPLATE class="card" SHADOWROOTMODE="CLO&#83;ED">'
        "<div>Animation</div></TEMPLATE></section>",
        encoding="utf-8",
    )
    with pytest.raises(ToolError) as caught:
        Scene(source, [])
    assert caught.value.code == "unsupported_format"
    assert "open" in caught.value.hint and "renderFrame" in caught.value.hint


def test_closed_shadow_markup_as_text_renders_normally(tmp_path, engines):
    product = render(
        tmp_path,
        """<!doctype html>
        <!-- <template shadowrootmode="closed"> -->
        <script>const example = '<template shadowrootmode="closed">';</script>
        <style>p::after {content:'<template shadowrootmode="closed">'}</style>
        <textarea><template shadowrootmode="closed"></textarea>
        <noscript><template shadowrootmode="closed"></template></noscript>
        <p>&lt;template shadowrootmode="closed"&gt;</p>""",
        engines,
        duration_ms=1,
    )
    assert product.properties["frame_count"] == 1


@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"width": 3}, "invalid_arguments"),
        ({"height": 0}, "invalid_arguments"),
        ({"fps": 61}, "invalid_arguments"),
        ({"duration_ms": 60_001}, "invalid_arguments"),
        ({"width": 3840, "height": 3840}, "size_limit"),
        ({"width": 128, "height": 128}, "size_limit"),
    ],
)
def test_rejects_invalid_timing_and_viewport_before_launch(tmp_path, options, code):
    with pytest.raises(ToolError) as caught:
        render(
            tmp_path,
            "<!doctype html>",
            WorkerContext({}, {}, 10_000, 10_000),
            **options,
        )
    assert caught.value.code == code


def test_reports_the_staged_output_size_limit(tmp_path, engines):
    with pytest.raises(ToolError) as caught:
        render(
            tmp_path,
            "<body>One frame</body>",
            replace(engines, max_output_bytes=100),
            duration_ms=1,
        )
    assert caught.value.code == "size_limit"


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("broken-background", "invalid_file"),
        ("animated-png", "unsupported_format"),
        ("animated-svg", "unsupported_format"),
    ],
)
def test_preserves_the_still_image_contract_in_css_backgrounds(
    tmp_path, engines, kind, code
):
    if kind == "broken-background":
        folder = tmp_path / "assets"
        folder.mkdir()
        (folder / "background.png").write_bytes(b"Broken image")
        url = "background.png"
        assets = [url]
    elif kind == "animated-svg":
        artwork = b"""<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">
            <rect width="20" height="20"><animate attributeName="fill" values="red;blue" dur="1s"/></rect>
        </svg>"""
        url = "data:image/svg+xml;base64," + base64.b64encode(artwork).decode("ascii")
        assets = []
    else:
        encoded = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(
            encoded,
            format="PNG",
            save_all=True,
            append_images=[Image.new("RGB", (4, 4), "blue")],
            duration=100,
            loop=0,
        )
        url = "data:image/png;base64," + base64.b64encode(encoded.getvalue()).decode(
            "ascii"
        )
        assets = []
    with pytest.raises(ToolError) as caught:
        render(
            tmp_path,
            f"<style>body {{background-image:url('{url}')}}</style>",
            engines,
            assets=assets,
            duration_ms=1,
        )
    assert caught.value.code == code


def test_embedded_still_image_and_gradient_render_on_the_first_frame(tmp_path, engines):
    artwork = b"""<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">
        <defs><linearGradient id="a"><stop stop-color="red"/></linearGradient></defs>
        <rect width="20" height="20" fill="url(#a)"/></svg>"""
    url = "data:image/svg+xml;base64," + base64.b64encode(artwork).decode("ascii")
    render(
        tmp_path,
        f'<body style="margin:0"><img src="{url}"></body>',
        engines,
        duration_ms=1,
    )
    pixels = subprocess.check_output(
        [
            engines.engines["ffmpeg"],
            "-v",
            "error",
            "-i",
            tmp_path / "export.mp4",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
    red, green, blue = pixels[(6 * 96 + 6) * 3 : (6 * 96 + 6) * 3 + 3]
    assert red > 220 and green < 30 and blue < 30


def test_self_contained_svg_can_embed_a_still_bitmap(tmp_path, engines):
    encoded = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(encoded, "PNG")
    bitmap = base64.b64encode(encoded.getvalue()).decode("ascii")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">
      <image width="20" height="20" href="data:image/png;base64,{bitmap}"/></svg>"""
    folder = tmp_path / "assets"
    folder.mkdir()
    (folder / "drawing.svg").write_text(svg, encoding="utf-8")
    product = render(
        tmp_path,
        '<img src="drawing.svg">',
        engines,
        assets=["drawing.svg"],
        duration_ms=1,
    )
    assert product.properties["frame_count"] == 1


def test_reports_an_external_svg_paint_resource(tmp_path, engines):
    folder = tmp_path / "assets"
    folder.mkdir()
    (folder / "drawing.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">'
        '<rect width="20" height="20" fill="url(other.svg#color)"/></svg>',
        encoding="utf-8",
    )
    with pytest.raises(ToolError) as caught:
        render(
            tmp_path,
            '<img src="drawing.svg">',
            engines,
            assets=["drawing.svg"],
            duration_ms=1,
        )
    assert caught.value.code == "unsupported_format"


def test_javascript_timers_follow_frame_time_while_the_encoder_is_busy(
    tmp_path, engines
):
    render(
        tmp_path,
        """<script>
        const start = Date.now();
        let ticks = 0;
        setInterval(() => ticks++, 200);
        window.renderFrame = time => {
          if (Date.now() - start !== Math.floor(time) || ticks !== Math.floor(time / 200)) {
            throw Error("Inconsistent frame clock");
          }
        };
    </script>""",
        engines,
    )


def test_reports_an_invalid_font_instead_of_exporting_the_fallback(tmp_path, engines):
    folder = tmp_path / "assets"
    folder.mkdir()
    (folder / "type.woff2").write_bytes(b"broken font")
    with pytest.raises(ToolError) as caught:
        render(
            tmp_path,
            """<style>
            @font-face {font-family:scene;src:url(type.woff2)}
            body {font-family:scene}
        </style><p>Scene title</p>""",
            engines,
            assets=["type.woff2"],
            duration_ms=1,
        )
    assert caught.value.code == "invalid_file"
