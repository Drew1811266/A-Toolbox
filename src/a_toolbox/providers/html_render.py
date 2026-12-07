"""Render seekable, offline HTML scenes to a verified silent H.264 movie."""

import json
import re
import subprocess
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from fractions import Fraction
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from a_toolbox.contracts import Product, ToolError, WorkerContext
from a_toolbox.html_assets import ASSET_TYPES, validate_asset_names

from .html_render_images import check_still_image, embedded_image
from .media_conversion import file_input

ORIGIN = "https://scene.invalid"
DOCUMENT = ORIGIN + "/input.html"
BROWSER_ARGS = (
    "--disable-background-networking",
    "--disable-quic",
    "--host-resolver-rules=MAP * ~NOTFOUND",
    "--proxy-server=http://offline.invalid:80",
    "--proxy-bypass-list=<-loopback>",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
)
POLICY = (
    "sandbox allow-scripts allow-same-origin; default-src 'none'; "
    "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "frame-src 'none'; worker-src 'none'; object-src 'none'; media-src 'none'; "
    "base-uri 'self'; form-action 'none'; frame-ancestors 'none'"
)
ISSUES = {
    "media": ("unsupported_format", "The HTML scene contains embedded audio or video."),
    "frame": (
        "unsupported_format",
        "The scene opens another page or embeds a document.",
    ),
    "blocked": (
        "unsupported_format",
        "The scene requested an unavailable resource. Supply referenced local files in assets.",
    ),
    "resource": ("invalid_file", "A scene resource could not be loaded or decoded."),
    "font": ("invalid_file", "A font used by the scene could not be loaded."),
    "motion": (
        "unsupported_format",
        "Use CSS, Web Animations or renderFrame for animated artwork.",
    ),
    "script": ("invalid_file", "A scene script or its renderFrame callback failed."),
}


@dataclass(frozen=True)
class RenderSettings:
    width: int
    height: int
    fps: int
    frames: int

    @classmethod
    def from_arguments(cls, arguments, max_pixels):
        width = arguments.get("width", 1280)
        height = arguments.get("height", 720)
        fps = arguments.get("fps", 30)
        duration = arguments.get("duration_ms")
        if any(type(n) is not int for n in (width, height, fps, duration)):
            raise ToolError(
                "invalid_arguments",
                "Supply integer dimensions, frame rate and duration.",
            )
        if not (2 <= width <= 3840 and 2 <= height <= 3840) or width % 2 or height % 2:
            raise ToolError(
                "invalid_arguments", "Supply even viewport dimensions from 2 to 3840."
            )
        if not (1 <= fps <= 60 and 1 <= duration <= 60_000):
            raise ToolError(
                "invalid_arguments", "Use 1–60 fps and a duration from 1 to 60000 ms."
            )
        if width * height > min(8_294_400, max_pixels):
            raise ToolError(
                "size_limit", "The requested viewport exceeds the pixel limit."
            )
        return cls(width, height, fps, (duration * fps + 999) // 1000)


class ShadowRootPreflight(HTMLParser):
    # These elements contain text in a scripting-enabled HTML document. The
    # stdlib parser's built-in set varies across supported Python versions.
    CDATA_CONTENT_ELEMENTS = (
        "script",
        "style",
        "title",
        "textarea",
        "noscript",
        "xmp",
        "iframe",
        "noembed",
        "noframes",
        "plaintext",
    )

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            mode = next(
                (value for name, value in attrs if name == "shadowrootmode"), None
            )
            if mode and mode.lower() == "closed":
                raise ToolError(
                    "unsupported_format",
                    "The scene declares a closed shadow root that the renderer cannot sample.",
                    "Use an open shadow root, or remove the declaration and draw with window.renderFrame(timeMs).",
                )


class Scene:
    def __init__(self, source, names):
        validate_asset_names(names)
        try:
            self.html = source.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ToolError("invalid_file", "Supply a UTF-8 HTML scene.") from exc
        if re.search("shadowrootmode", self.html, re.IGNORECASE | re.ASCII):
            parser = ShadowRootPreflight()
            parser.feed(self.html)
            parser.close()
        self.assets = {name: source.parent / "assets" / name for name in names}
        self.document_served = False
        self.issue = None
        self.loading = set()
        self.images = set()
        self.new_images = set()

    def report(self, issue):
        if self.issue is None:
            self.issue = issue

    def check(self, issue=None):
        problem = (
            issue
            if issue in ("media", "frame", "blocked", "motion")
            else self.issue or issue
        )
        if problem:
            raise ToolError(*ISSUES[problem])

    def requested(self, event):
        kind = event["type"]
        if kind in ("Image", "Font", "Stylesheet", "Script", "Fetch", "XHR"):
            self.loading.add(event["requestId"])
        if kind == "Image":
            url = event["request"]["url"]
            if url not in self.images and url.startswith(("data:", ORIGIN + "/")):
                self.images.add(url)
                self.new_images.add(url)

    def loading_failed(self, event):
        if event["requestId"] in self.loading:
            self.loading.discard(event["requestId"])
            if not event.get("canceled"):
                self.report("blocked" if event.get("blockedReason") else "resource")

    def resources_ready(self, page):
        # Layout and a renderFrame callback can start fresh loads after page.goto().
        # Route fulfillment completes locally while Playwright pumps browser events.
        while self.loading:
            self.check()
            page.wait_for_timeout(10)
        if not self.new_images:
            return False
        images, self.new_images = self.new_images, set()
        pending = list(images)
        while pending:
            url = pending.pop()
            if url.startswith("data:"):
                media_type, stream = embedded_image(url)
            else:
                asset = self.assets.get(unquote(urlsplit(url).path[1:]))
                if asset is None:
                    self.check("blocked")
                media_type, stream = ASSET_TYPES[asset.suffix.lower()], asset.open("rb")
            with stream:
                for embedded in check_still_image(stream, media_type):
                    if embedded not in self.images:
                        self.images.add(embedded)
                        images.add(embedded)
                        pending.append(embedded)
        # A corrupt CSS background image does not fire an error on the element.
        self.check(
            page.evaluate(
                "urls => window.__aToolboxScene.decodeImages(urls)", list(images)
            )
        )
        return True

    def route(self, route):
        request = route.request
        if (
            not self.document_served
            and request.url == DOCUMENT
            and request.is_navigation_request()
        ):
            self.document_served = True
            route.fulfill(
                body=self.html,
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "Content-Security-Policy": POLICY,
                    "X-Content-Type-Options": "nosniff",
                    "X-DNS-Prefetch-Control": "off",
                    "Referrer-Policy": "no-referrer",
                },
            )
            return
        if (
            request.url.startswith(ORIGIN + "/")
            and request.method == "GET"
            and not request.is_navigation_request()
        ):
            # Only previously validated snapshot names enter filesystem paths.
            name = unquote(urlsplit(request.url).path[1:])
            if asset := self.assets.get(name):
                route.fulfill(
                    path=asset,
                    headers={
                        "Content-Type": ASSET_TYPES[asset.suffix.lower()],
                        "X-Content-Type-Options": "nosniff",
                    },
                )
                return
        self.report("blocked")
        route.abort("blockedbyclient")

    def block_socket(self, route):
        self.report("blocked")
        route.close(code=1008, reason="Offline HTML scene")


def check_size(output, limit):
    if output.is_file() and output.stat().st_size > limit:
        raise ToolError("size_limit", "The exported MP4 exceeds the output size limit.")


@contextmanager
def encoder(output, settings, context):
    command = [
        context.engines["ffmpeg"],
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-protocol_whitelist",
        "pipe",
        "-f",
        "image2pipe",
        "-framerate",
        str(settings.fps),
        "-c:v",
        "png",
        "-i",
        "pipe:0",
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movie_timescale",
        str(settings.fps * 1000),
        "-movflags",
        "+faststart",
        "-fs",
        str(context.max_output_bytes),
        "-f",
        "mp4",
        output,
    ]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        try:
            yield process.stdin
            process.stdin.close()
            result = process.wait()
            check_size(output, context.max_output_bytes)
            if result:
                raise ToolError(
                    "conversion_failed", "FFmpeg could not encode the rendered frames."
                )
        except BrokenPipeError as exc:
            check_size(output, context.max_output_bytes)
            raise ToolError(
                "conversion_failed", "FFmpeg stopped while encoding a frame."
            ) from exc
        finally:
            if process.poll() is None:
                process.kill()
            with suppress(BrokenPipeError):
                process.stdin.close()


def render(browser, scene, settings, output, context):
    with browser.new_context(
        viewport={"width": settings.width, "height": settings.height},
        device_scale_factor=1,
        offline=True,
        service_workers="block",
        accept_downloads=False,
        locale="en-US",
        timezone_id="UTC",
    ) as session:
        session.route("**/*", scene.route)
        session.route_web_socket("**/*", scene.block_socket)
        session.add_init_script(
            path=Path(__file__).parents[1] / "assets/html-render.js"
        )
        page = session.new_page()
        session.on("page", lambda _: scene.report("frame"))
        page.on("pageerror", lambda _: scene.report("script"))
        page.on("frameattached", lambda _: scene.report("frame"))
        devtools = session.new_cdp_session(page)
        devtools.on("Network.requestWillBeSent", scene.requested)
        devtools.on(
            "Network.loadingFinished",
            lambda event: scene.loading.discard(event["requestId"]),
        )
        devtools.on("Network.loadingFailed", scene.loading_failed)
        devtools.send("Network.enable")
        devtools.send("Animation.enable")
        devtools.send("Animation.setPlaybackRate", {"playbackRate": 0})
        page.clock.install(time="1999-12-31T00:00:00Z")
        page.clock.pause_at("2000-01-01T00:00:00Z")
        page.goto(DOCUMENT, wait_until="load")
        scene.check(page.evaluate("() => window.__aToolboxScene.ready()"))
        scene.resources_ready(page)
        with encoder(output, settings, context) as stream:
            previous_tick = 0
            for number in range(settings.frames):
                # The JS timer API ticks in whole milliseconds. CSS, WAAPI and
                # the author-supplied callback also receive the fractional part.
                tick = number * 1000 // settings.fps
                if tick > previous_tick:
                    page.clock.run_for(tick - previous_tick)
                    previous_tick = tick
                time_ms = number * 1000 / settings.fps
                scene.check(
                    page.evaluate(
                        "time => window.__aToolboxScene.render(time)", time_ms
                    )
                )
                scene.resources_ready(page)
                pixels = page.screenshot(type="png", animations="allow", scale="css")
                if scene.resources_ready(page):
                    pixels = page.screenshot(
                        type="png", animations="allow", scale="css"
                    )
                scene.check(page.evaluate("() => window.__aToolboxScene.issue"))
                stream.write(pixels)


def verify(output, settings, context):
    command = [
        context.engines["ffprobe"],
        "-v",
        "error",
        *file_input("mov"),
        "-count_frames",
        "-show_entries",
        (
            "stream=codec_type,codec_name,pix_fmt,width,height,time_base,start_pts,duration_ts,"
            "avg_frame_rate,r_frame_rate,nb_frames,nb_read_frames:format=start_time,duration"
        ),
        "-of",
        "json",
        output,
    ]
    result = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    invalid = ToolError(
        "invalid_output",
        "The MP4 could not be verified against the requested frame timeline.",
    )
    if result.returncode or result.stderr:
        raise invalid
    try:
        metadata = json.loads(result.stdout)
        (video,) = metadata["streams"]
        duration = Fraction(settings.frames, settings.fps)
        if not (
            (video["codec_type"], video["codec_name"], video["pix_fmt"])
            == ("video", "h264", "yuv420p")
            and (video["width"], video["height"]) == (settings.width, settings.height)
            and int(video["nb_frames"])
            == int(video["nb_read_frames"])
            == settings.frames
            and Fraction(video["r_frame_rate"])
            == Fraction(video["avg_frame_rate"])
            == settings.fps
            and video["start_pts"] == 0
            and int(video["duration_ts"]) * Fraction(video["time_base"]) == duration
            and Fraction(metadata["format"]["start_time"]) == 0
            and abs(Fraction(metadata["format"]["duration"]) - duration)
            <= Fraction(1, 1_000_000)
        ):
            raise invalid
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        raise invalid from exc
    return {
        "width_px": settings.width,
        "height_px": settings.height,
        "fps": settings.fps,
        "frame_count": settings.frames,
        "duration_ms": round(float(duration * 1000), 6),
        "video_codec": "h264",
        "audio_codec": None,
    }


def run(
    operation: str, source: Path, output: Path, arguments: dict, context: WorkerContext
) -> Product:
    if operation != "html_render_video":
        raise ToolError(
            "invalid_arguments", "Select the HTML animation render operation."
        )
    settings = RenderSettings.from_arguments(arguments, context.max_pixels)
    scene = Scene(source, arguments.get("assets", []))
    from playwright.sync_api import Error, TimeoutError, sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(
                executable_path=context.engines["chromium"],
                headless=True,
                chromium_sandbox=True,
                args=list(BROWSER_ARGS),
            )
        except Error as exc:
            raise ToolError(
                "dependency_unavailable",
                "The configured Chromium could not start with its sandbox enabled.",
                "Check the browser installation and sandbox support.",
            ) from exc
        with browser:
            version = browser.version
            try:
                render(browser, scene, settings, output, context)
            except TimeoutError as exc:
                scene.check()
                raise ToolError(
                    "timeout",
                    "The HTML scene did not finish loading or drawing a frame.",
                ) from exc
            except Error as exc:
                scene.check()
                raise ToolError(
                    "invalid_file", "The HTML scene could not finish drawing a frame."
                ) from exc
    return Product(verify(output, settings, context), "Chromium", version)
