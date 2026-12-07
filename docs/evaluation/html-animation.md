# Local HTML animation export

## Engine selection on 7 December 2026

The input is an existing HTML/CSS/JavaScript animation with a known timeline. The required output is a silent local H.264 MP4 with a fixed viewport, frame rate and duration. The agent can author or adapt the scene and pass the export to other A-Toolbox operations. Rendering requires a browser and an encoder. The project does not distribute a browser, codec binary or generative model in its wheel.

| Candidate | Evidence and fit |
| --- | --- |
| Playwright and FFmpeg | Playwright exposes browser contexts, network routing and browser time controls. We use the 1.65.3 Python release, which supplies the driver and uses the same Python environment as the MCP worker. Scrapy’s independently maintained `scrapy-playwright` 0.0.48 shows adoption of the Python library for controlling browser sessions. Our local frame comparison below measures the video use case. [Python package](https://pypi.org/project/playwright/1.65.3/) · [Clock API](https://playwright.dev/python/docs/clock) · [Scrapy integration](https://pypi.org/project/scrapy-playwright/0.0.48/) |
| HyperFrames 0.10.20 | Apache-2.0. An agent can author seekable HTML compositions with animation adapters, timelines and sound. Its local Chromium/FFmpeg pipeline rendered our existing CSS scene after the root was annotated as a composition. Revisit for multi-scene authoring, synchronization of audiovisual tracks or a significant throughput improvement on our fixtures. [Tagged release](https://github.com/heygen-com/hyperframes/releases/tag/v0.10.20) · [Project documentation](https://github.com/heygen-com/hyperframes) |
| Remotion 4.0.549 | Its frame-number-driven React components suit template-based video creation. Adopting it for an existing HTML file would introduce a React composition or adaptation layer. Its free and company licenses also have different eligibility requirements. We reviewed its interface and terms; we did not time a React rewrite of the HTML fixture. [Frame model](https://www.remotion.dev/docs/idea) · [Published package](https://www.npmjs.com/package/remotion/v/4.0.549) · [Licensing](https://www.remotion.dev/pricing) |

### Common fixture

The original probe used Windows, a Ryzen 9 9950X, Chrome 158.0.8127.38, Node 24.21.0 and FFmpeg 9.1. Three CSS markers traversed the same distance over three seconds with linear, ease-in and ease-out timing. Both candidates wrote an H.264 1280 × 720 MP4 at 30 fps. The measurements include process startup and encoding and exclude installation. [Fixture](../../examples/html-animation/timing.html)

| Local command | Wall time | Encoded bytes | Decoded frames |
| --- | ---: | ---: | ---: |
| Playwright Core 1.65.2 with a screenshot pipe to FFmpeg | 3.76 s | 43,511 | 90 |
| HyperFrames 0.10.20, one render worker | 13.30 s | 55,917 | 90 |

We decoded the marker positions across all frames. The largest center-position difference between the two outputs was one pixel. These are individual observations on a short silent fixture. The shipped implementation uses the pinned Python binding, checks local inputs and reopens the output before publication. Its end-to-end measurements are separate.

## Input and timeline

The worker receives a read-only snapshot of a UTF-8 HTML or HTM file and up to 64 explicitly supplied local assets. Asset names are slash-separated paths under the HTML directory. Unicode and spaces are supported. Portable names exclude traversal, Windows device names, filename aliases differing only by case, and URL query, fragment or percent escape characters. Nested CSS references and fonts must be listed using their path relative to the entry HTML. Input bytes are counted across the scene.

The public clock starts at zero and samples frame `n` at `1000*n/fps` milliseconds. A render contains `ceil(duration_ms*fps/1000)` frames. CSS and Web Animations are seekable. A page can implement `window.renderFrame(timeMs)` to draw the requested instant on a canvas or update the DOM. Export dimensions are CSS pixels at device scale one. The frame rate, dimensions, actual duration and frame count travel with the new MP4. Font substitution can affect text measurements across platforms. Bundle licensed local web fonts for typography-sensitive exports. The first release handles visual animations with local resources.

Open declarative shadow roots and script-created shadow roots participate in frame sampling. A parser-created `<template shadowrootmode="closed">` receives an unsupported-input error with a hint to use an open root or an explicit drawing callback. Still image assets can use self-contained SVG with fragment references and embedded bitmaps. Raster or SVG image resources with their own playback timelines require conversion to a seekable page animation first.

## Segment checks

- **Input handling.** All 25 workspace, explicit-asset and worker regressions passed on Windows. They covered Unicode filenames, shared limits, absent and unlisted files, an asset resolving outside the entry directory, interrupted work and retries. [Asset tests](../../tests/test_html_assets.py) · [Workspace tests](../../tests/test_workspace.py)
- **Readiness.** A Windows run of 120 registry and adjacent tests exercised missing packages, disabled providers, incompatible codec builds and preservation of `video_frame`. The real screenshot trial passed with configured Chrome 158.0.8127.38 and Playwright-managed Chromium 159.0.8154.6. An empty browser cache remained empty during discovery. The registry reports an installation hint when a dependency is unavailable. [Registry checks](../../tests/test_html_readiness.py)
- **Task library.** All 11 catalog and browser checks passed. Offline Chrome 158.0.8127.38 also exercised both the CLI-generated library with missing Chromium and the standalone example with a missing Python extra, in all six languages at widths 320, 390, 600, 768, 1024 and 1440 pixels. All 72 combinations passed filename search, MP4 output search, task details and translated setup text with zero external requests or page exceptions. The English task could still be opened with JavaScript disabled. [Browser checks](../../tests/test_catalog_browser.py) · [Standalone library](../design/supported-tasks.html)
- **Frame sampling.** We checked decoded pixels for CSS keyframes, Web Animations with delays and rate changes, pauses and resumes, and a Canvas drawn by `renderFrame`. The four-frame shadow-root marker moved to x = 0, 15, 30 and 45. The paused marker moved to x = 0, 15, 15 and 30. Font, image, script, WebSocket and unsupported embedded-media cases produced structured errors. The output check decodes and counts every frame with ffprobe. [Renderer tests](../../tests/test_html_render.py)
- **Interruption.** The browser's temporary profile uses a short supervisor-owned path so that Chromium can create its Unix sockets even in a deeply nested workspace. Windows waits for Job Object termination and release of profile handles. Playwright's browser on POSIX starts in its own process group. We qualified psutil 7.2.2, the same release already used by the project's lifecycle tests, to track those descendants by PID and creation time. A real Debian render was cancelled and a second exceeded its deadline. Both returned with zero live Chromium, crashpad or FFmpeg processes, removed staging and permitted an immediate retry. [Process supervision](../../src/a_toolbox/html_processes.py) · [Lifecycle tests](../../tests/test_html_processes.py) · [psutil package](https://pypi.org/project/psutil/7.2.2/)

## Packaged interfaces

We installed the wheel and source archive separately and launched the installed CLI and stdio server outside the checkout. Each trial rendered the CSS example through MCP, passed the returned path to `video_frame`, verified the marker colors at exactly 1,500 ms, and checked that the original HTML had the same SHA-256 afterward. The catalog was opened in a real browser in all six languages in both Ready and Needs setup states. A separate Windows base-only installation kept `video_frame` available and gave instructions for installing the HTML extra. [Acceptance client](../../tests/acceptance_html.py)

| Installation | Browser and media engine | Render wall time | Output |
| --- | --- | ---: | ---: |
| Windows x64, Python 3.13.15, wheel | Chrome 158.0.8127.38, FFmpeg 9.1 | 4.47 s | 39,522 bytes |
| Windows x64, Python 3.13.15, source | Same | 4.42 s | 39,522 bytes |
| Debian 13 x64, Python 3.13.18, wheel | Chromium 156.0.8078.129, FFmpeg 7.1.6 | 4.05 s | 38,919 bytes |
| Debian 13 x64, Python 3.13.18, source | Same | 4.06 s | 38,919 bytes |

These individual timings cover the MCP render call, including snapshotting, browser startup, encoding, output verification and publication. Every output contained 90 frames of 1280 × 720 H.264 at 30 fps and lasted three seconds. The Debian installations ran as a non-root user with networking disabled and Playwright’s published container profile for Chromium sandbox support. Windows also passed 74 focused checks and the installed MCP/browser acceptance on the minimum Python series, 3.11.16. A fresh Windows install with just the HTML extra rendered a one-frame MP4 and extracted its PNG using FFmpeg without Pillow installed. [Playwright container profile](https://playwright.dev/docs/docker)

The all-engines Windows run passed 437 tests and skipped the four POSIX-specific process tests. Two closed-shadow input cases added after this run's collection passed in a separate strict run of all 26 renderer tests. On Debian, the installed wheel passed 413 of 443 tests, including the POSIX cases. The 30 skips covered optional matting, narration, whisper.cpp and a Deno-specific check. All HTML tests ran on Debian. The source, wheel, catalog, renderer and native worker checks used local files and required no web service.

To repeat the installed trial, run these commands from a source checkout with the release installed in the active environment. The first command opens the catalog in the specified browser in addition to running the MCP export. The second checks how an installation reports missing render prerequisites.

```sh
python tests/acceptance_html.py --installed --catalog-browser /path/to/chromium
python tests/acceptance_html.py --installed --expect-unavailable
```
