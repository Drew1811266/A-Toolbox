# Render a local HTML animation to MP4

The agent supplies a workspace HTML file and receives a silent H.264 MP4 it can pass to `video_frame`. A short comparison on the same CSS animation favored Playwright and FFmpeg for this task. HyperFrames remains a candidate for authoring multi-scene videos with sound.

| Segment | Implementation | Acceptance |
| --- | --- | --- |
| Inputs and readiness | Register the optional HTML provider and operator-selected Chromium. Snapshot the HTML and explicitly listed neighboring assets under one input byte limit. | Offline discovery distinguishes Ready, Needs setup and Disabled. Bad arguments, missing assets and out-of-workspace inputs fail cleanly. |
| Frame rendering | Render each timestamp in a fresh browser context, stream its pixels to FFmpeg, and reopen the output. Support CSS and Web Animations and a JavaScript `window.renderFrame(timeMs)` callback for drawing a specific instant. | Decode representative CSS and Canvas exports, check movement at known frames, frame count, duration, dimensions and silent H.264. Verify blocked dependencies, resource limits and cleanup. |
| User interface | Add discovery and setup information to the existing Task library in English, Simplified Chinese, Spanish, French, Japanese and Korean. Document the optional installation and a working agent call. | Check HTML filename and MP4 searches, each language, and the catalog with a missing dependency. |
| Package | Build the wheel and source archive and exercise the installed CLI and stdio MCP server. | Open the installed catalog, render the example and extract a frame by passing the returned path to `video_frame`. Record platform, versions, timing, failure cases and residual limits in the evaluation. |

The output covers frame timestamps from zero up to the requested duration, exclusive. A fractional last frame is rounded up to one video frame. The first release accepts local, seekable animations and a fixed viewport. An unattended export uses only the supplied scene files. Sound mixing and interactive recording require separate contracts.
