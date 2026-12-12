# A-Toolbox

A-Toolbox is an extensible Model Context Protocol (MCP) server that lets AI agents inspect, search, and transform images, audio, video, and documents in a local workspace.

Agents can also download a public video into the workspace. Each export creates a new file under `exports/` and returns a path the agent can pass to another tool. Originals stay in place.

| Task | Input | Result |
| --- | --- | --- |
| `asset_inspect(path)` | An image, audio file, movie, PDF, DOCX or ODT | JSON with observed properties, candidate installed tasks and supported conversion targets. For example, an MP4 with a second audio track can still provide a frame. |
| `document_extract(path, ocr?)` | A local PDF | JSON with numbered pages, extraction method and lines of text for page citations. |
| `asset_search(path, query, mode?, limit?)` | A workspace folder | Ranked local matches with the source file and a page number or time when available. |
| `image_convert(path, target_format, background?)` | Still 8-bit JPEG or PNG | JPEG ↔ PNG at the displayed dimensions. JPEG uses quality 90 and 4:4:4 color sampling. Supply a `#RRGGBB` background when the PNG contains transparent pixels. |
| `image_resize(path, max_edge_px)` | Still JPEG or PNG | The same format, fitted to the longest edge. Applies EXIF orientation, keeps transparency and avoids enlarging a small image. |
| `image_remove_background(path)` | Portrait or single-product photo in JPEG or PNG | A same-size transparent PNG with soft edges, ready to resize or composite. |
| `audio_convert(path, target_format)` | Mono or stereo 16-bit PCM WAV or FLAC | WAV ↔ FLAC at the original rate, with identical decoded samples and channel order. |
| `audio_trim(path, start_ms, end_ms)` | Mono or stereo PCM WAV or MP3 | A 16-bit PCM WAV at the decoded sample rate. The start is inclusive and the end is exclusive. |
| `text_to_speech(path, voice="heart")` | UTF-8 English text file, up to 2,000 characters | A 24 kHz, mono, 16-bit PCM WAV. Choose the Heart or Michael preset and pass the returned file to trimming or subtitles. |
| `video_download(url)` | HTTPS link to one public video on an enabled site | A single SDR H.264 MP4 with its original audio in AAC when present. Requires internet access. |
| `html_render_video(path, duration_ms, width?, height?, fps?, assets?)` | Local HTML or HTM animation and its listed assets | A silent H.264 MP4. Set the viewport and frame rate, then use the returned path with `video_frame`. |
| `video_convert(path, target_format)` | Self-contained, nonfragmented MP4 or MOV with one SDR H.264 video stream and optional AAC audio | MP4 ↔ MOV by stream copy. The encoded picture and sound retain their timing. Extra tracks or unsupported playback metadata produce an error. |
| `video_frame(path, time_ms)` | H.264 video in MP4 | A PNG of the first displayed frame at or after the requested offset from the first frame. Returns its actual timestamp. |
| `video_detect_cuts(path)` | H.264 video in MP4 | A JSON list of hard cuts. Each entry gives the first frame of the incoming shot and a timestamp you can pass to `video_frame`. An uninterrupted shot produces an empty list. |
| `media_generate_subtitles(path, language="en")` | Up to 30 minutes of English, Chinese, Spanish, French, Japanese or Korean speech in PCM WAV, MP3, or H.264 MP4 with AAC or MP3 audio | An editable UTF-8 SRT with cues on the source playback timeline. Select the spoken language with `en`, `zh`, `es`, `fr`, `ja` or `ko`. |
| `document_convert(path, target_format)` | Self-contained Writer DOCX or ODT | DOCX ↔ ODT as an editable document. Supports paragraphs, simple tables, embedded PNG/JPEG pictures and explicit paragraph page breaks. Accept or reject tracked edits and convert fields to plain text first. |
| `document_to_pdf(path)` | Self-contained DOCX or ODT | A PDF rendered by local LibreOffice Writer, with a verified page count. Pagination depends on installed fonts. |

For a conversion, set `target_format` to the lowercase destination, such as `jpeg`, `mov` or `odt`. Both `.jpg` and `.jpeg` are accepted as JPEG input. For example, `image_convert` with `{"path":"art/logo.png","target_format":"jpeg","background":"#ffffff"}` returns a `.jpg` with a white background. To keep an editable copy of a document and make a PDF, call `document_convert` with `{"path":"drafts/brief.docx","target_format":"odt"}`, then pass its `output.path` to `document_to_pdf`. [Qualified formats and platforms](docs/evaluation/format-conversion-release.md) · [Roadmap for additional formats](docs/superpowers/plans/2026-12-06-format-conversion.md#broader-coverage-by-asset-type)

Image conversion removes EXIF (including GPS), XMP, JPEG comments and PNG text chunks. It copies any compatible ICC profile in full, including its description and copyright.

## Inspect, read and search local assets

The `library` provider is enabled by default. Add `"library"` when an existing configuration lists providers explicitly. The Task library and `toolbox_status` show separate setup information for PDF extraction methods and search modes.

* **Inspect a file.** Call `asset_inspect` with `{"path":"clips/interview.mp4"}`. The response includes stream indexes and codecs, candidate tool names and the targets offered by this installation. JPEG and PNG reports include transparency and displayed dimensions. The image reader also recognizes WebP, GIF, BMP and TIFF. Media inspection accepts WAV, FLAC, MP3, Ogg, MP4, MOV, M4A, MKV and WebM through ffprobe. Each conversion still verifies its own output.
* **Cite a PDF.** Call `document_extract` with `{"path":"catalog.pdf"}`. The JSON contains one-based pages and lines. An OCR line also includes its location in raster pixels. Native text uses the documents extra. For printed English scans, install the optional OCR packages and English data once using the commands below. The default `auto` reads native text and can recognize scanned pages in the same document. `off` reads native text alone and `always` renders every page for OCR. The page report identifies empty and unreadable pages. The limit is 250 pages per call.
* **Find a passage.** Call `asset_search` with `{"path":"interviews","query":"launch date"}`. Text mode uses literal phrase matching on PDF lines, extracted page JSON, UTF-8 TXT or Markdown lines, and SRT cues. Results have a relative file path and a page, line or playback interval. If an SRT has exactly one same-stem media file beside it, the hit names that file and includes the subtitle path. Search a scan by extracting it first and selecting the folder containing its JSON export.
* **Find a picture or moment.** Install the optional visual pack, then call `asset_search` with `{"path":"footage","mode":"visual","query":"a yellow suitcase with wheels","limit":3}`. It ranks JPEG, PNG and still WebP images, plus up to eight sampled frames per H.264 MP4. Pass a video hit's `path` and `start_ms` to `video_frame` as `path` and `time_ms`. A score orders candidates for the query. Brief appearances between sampled frames can be missed.

```sh
uv sync --locked --inexact --extra documents --extra ocr --extra visual
uv run --no-sync a-toolbox models install tesseract-eng-fast
uv run --no-sync a-toolbox models install siglip2-base-int8
```

The English OCR data is 4.1 MB. The visual model and tokenizer total 412.4 MB as a verified pack. For offline setup, use `--from-file` with the local English `eng.traineddata`, or the visual pack ZIP or directory holding `onnx/model_int8.onnx` and `tokenizer.json` from its pinned revision. Search builds its index for each request from the current snapshot. The folder budget is 256 supported files, up to 10,000 directory entries and the configured total input size. Visual ranking accepts up to 128 images or sampled frames per request. Searching `.` skips the generated exports directory. Select `exports` explicitly to search previous results. [Inspection and search checks](docs/evaluation/agent-asset-workflows.md)

## Open the task catalog

From the project root, with Python 3.11 or later and uv installed, run

```sh
uv sync --locked --inexact --extra image --extra documents
uv run --no-sync a-toolbox tasks
```

The second command checks this installation and opens the **Task library** in your browser. Choose an input type, filter by availability, or search by task, format or MCP tool name. Choose **Web links** or search for `YouTube` to find the downloader. Search for `interview.mp4` to see tasks that accept MP4 files. Searching for `MP4` also includes tasks that produce them.

Select a task to see its details beside the results. On a phone, tap a task to expand it in place. Background removal shows a photo and its transparent cutout. PDF extraction shows the source text beside its page and line citations. Each task lists its exact MCP name, plug-in and parameters. A filename search narrows conversion directions to the matching input and shows their readiness, restrictions and expected losses.

The library and its examples work offline, including with an empty asset folder. Settings shows when availability was checked. Rerun `tasks` after installing a plug-in or model to refresh it. Use `tasks --no-open` to print the page path or `status` to print the registry as JSON. [Example library](docs/design/supported-tasks.html) · [Desktop view](docs/design/task-library-desktop.png) · [Phone view](docs/design/task-library-phone.png)

Pillow supplies image resizing and conversion. Audio and video processing need matching local FFmpeg and ffprobe executables with the listed codecs. Narration uses its own local CPU runtime. Document export needs LibreOffice Writer and the Python documents extra. You can start with just `uv sync --locked --extra image` and add engines later. [Compatibility record](docs/evaluation/compatibility.md) · [FFmpeg downloads](https://ffmpeg.org/download.html) · [LibreOffice downloads](https://www.libreoffice.org/download/download-libreoffice/)

For a downloaded release wheel, activate a Python virtual environment and run these commands from the wheel’s directory. The catalog opens for the selected asset workspace. An offline installation can add `--no-index --find-links /path/to/wheelhouse` to the install command when the dependency wheels are available locally.

```sh
python -m pip install "./a_toolbox-0.9.0-py3-none-any.whl[image,documents]"
python -m a_toolbox tasks --workspace /path/to/assets
```

### Choose the display language

Open **Settings → Language** in the upper-right corner of the Task library. Choose **English** (the default), **简体中文**, **Español**, **Français**, **日本語**, or **한국어**. Switching languages preserves your search, filters and selected task. All six languages work offline. The choice is remembered for this library in the same browser when it allows local storage.

You can search in any supported language, regardless of which one is displayed. For example, `字幕`, `자막`, `subtítulos`, and `sous-titres` all find the subtitle generator. Commands, tool names, and parameter values can be copied exactly as shown. A plug-in with no translation displays its original text. [Contribute a translation](docs/translations.md)

## Use the tools from Codex

Open this repository as a trusted project in your existing Codex app. The project configuration starts the toolbox server over stdio with `uv run --no-sync python -m a_toolbox serve`. This lets Windows update the package's console launcher while Codex is open. Start a project chat after setup so the host discovers the server. [Project MCP configuration](.codex/config.toml) · [Codex MCP setup](https://developers.openai.com/codex/mcp/)

Try asking, “Take the frame at 12 seconds from `tests/fixtures/assets/numbered.mp4`, then resize that frame to 640 pixels on its longest edge. Give me the final path.” The first call returns an `output.path` like `exports/<job-id>/numbered.png`. The agent supplies that exact string as `path` to `image_resize`. The fixture produces a 640 × 360 PNG of frame 300.

Other local MCP hosts can launch `a-toolbox serve --workspace /absolute/path/to/assets`. Launch from the configured project directory or pass an absolute `--config` path. Install with `python -m pip install -e ".[image,documents]"` if using a Python virtual environment directly. `toolbox_status` is always available. MCP advertises the export tools that are ready at server startup.

## Render HTML to MP4

Install the `html` extra, a Chromium browser, and FFmpeg with ffprobe and the libx264 encoder. From a checkout, run

```sh
uv sync --locked --inexact --extra html
uv run --no-sync python -m playwright install chromium
uv run --no-sync a-toolbox tasks
```

For a wheel, add `html` to the extras in the installation command above, then run `python -m playwright install chromium`. To use an existing compatible browser, set `engines.chromium` to its executable in the operator configuration. If your configuration explicitly lists providers, include `"html"`. Once set up, the render runs locally. Refresh the catalog or reconnect the MCP host to see the tool. [Browser installation](https://playwright.dev/python/docs/browsers)

On Linux, run the browser as a regular user with Chromium sandbox support. For a container, Playwright documents a compatible user and seccomp configuration. [Container setup](https://playwright.dev/docs/docker)

Try `html_render_video` with the following arguments from this repository. Pass the resulting `output.path` to `video_frame` with `time_ms=1500` to inspect the midpoint. [Example HTML](examples/html-animation/timing.html)

```json
{"path":"examples/html-animation/timing.html","duration_ms":3000,"width":1280,"height":720,"fps":30}
```

Use UTF-8 HTML with inline CSS and JavaScript. For neighboring files, add `"assets":["styles/main.css","motion.js","images/logo.png"]` and reference those same paths in the page. Filenames are relative to the HTML directory, including resources used by a stylesheet. List up to 64 CSS, JS, PNG, JPEG, WebP, SVG, WOFF or WOFF2 files. Use still artwork and bundle fonts when the result needs a specific typeface. The HTML and listed assets share the workspace input byte limit. Remote resources and interactive input are outside this export profile.

CSS and Web Animations use the requested frame time. For a procedural JavaScript or Canvas scene, implement `window.renderFrame = (timeMs) => { /* draw this instant */ }`. Render one frame for each timestamp below `duration_ms`; a partial final interval rounds up to the next frame boundary. The default is 1280 × 720 at 30 fps. The tool accepts 1–60,000 ms, 1–60 fps and even dimensions from 2 to 3840 pixels, within 8,294,400 pixels and the configured pixel budget. Sound and embedded video require a separate media workflow. [Renderer evaluation](docs/evaluation/html-animation.md)

## Download a public video

Install a matching FFmpeg/ffprobe pair and the `download` extra. YouTube also needs Deno 2.3 or later. Put the executables on PATH or set their paths under `[engines]` in the operator configuration. For a wheel installation, add `download` to the extras in the wheel command above. From a checkout, run these commands. [Deno installation](https://docs.deno.com/runtime/getting_started/installation/) · [FFmpeg downloads](https://ffmpeg.org/download.html)

```sh
uv sync --locked --inexact --extra download --extra image
uv run --no-sync a-toolbox tasks
```

If your configuration lists enabled providers, include `"download"`. **YouTube and Bilibili are enabled by default.** Supply a public link to one finished video the publisher allows you to save. YouTube accepts watch, Shorts and `youtu.be` links. Bilibili accepts single-part `/video/BV…/` links with downloads enabled. The worker joins compatible Bilibili picture and audio tracks locally and checks the complete MP4. The Task library and `toolbox_status` show each configured site's readiness offline. [Platform evaluation](docs/evaluation/media-platform-expansion.md)

To select sites, add a `[download]` section to the operator configuration and reconnect the agent. For example, this configuration enables Bilibili alone. It requires FFmpeg and ffprobe and can run on a machine without Deno.

```toml
[download]
sites = ["bilibili"]
```

Facebook Reels (`"facebook"`) and native full-screen video Pins (`"pinterest"`) are **opt-in pilots**. They look for a download link offered on the public post for the same native file. Playback-only posts return a structured error. Public tests have verified these refusals. A successful publisher-enabled export is still needed for each pilot. X, Vimeo and Xiaohongshu remain under evaluation. [Individual platform release checks](docs/evaluation/media-platform-expansion.md#release-decision)

To try a verified Bilibili example, call `video_download` with `{"url":"https://www.bilibili.com/video/BV1Yb411g7VV/"}`. The film is *Spring* by Blender Foundation, licensed CC BY 4.0. The returned `output.path` can go directly into `video_frame`, `video_convert` or another local media tool. [Bilibili post](https://www.bilibili.com/video/BV1Yb411g7VV/) · [Film credits and license](https://commons.wikimedia.org/wiki/File:Spring_-_Blender_Open_Movie.webm)

For example, call `video_download` with `{"url":"https://youtu.be/HOfdboHvshg"}` to save the Blender Foundation’s *Sintel* trailer. The result supplies the canonical watch page in `source.url` and a workspace path such as `exports/<job-id>/youtube-HOfdboHvshg.mp4` in `output.path`. Pass that path to `video_frame` with `time_ms=1000` to extract a PNG. The defaults allow 90 seconds per job, 160 MiB of network transfer and 128 MiB of staged output. For a larger video on a slow connection, set `limits.timeout_seconds` and give the MCP client a longer tool timeout. [Trailer](https://www.youtube.com/watch?v=HOfdboHvshg) · [Blender Foundation's reuse terms](https://durian.blender.org/sharing/)

## Read a script aloud

Install the narration extra and its 93.4 MB two-voice pack once. The server reads the local script and runs synthesis on CPU. An agent call works offline and each result includes the preset, model revision, sample count and duration.

```sh
uv sync --locked --inexact --extra narration
uv run --no-sync a-toolbox models install kokoro-en-v1-q8
uv run --no-sync a-toolbox tasks
```

For offline setup, append `--from-file /path/to/kokoro-en-v1-q8.zip` to import a pack copied from another installation. You can also pass a directory containing the pinned tokenizer, graph and two voice files in their original subdirectories. Both routes check the complete pack's SHA-256. Reconnect the project's MCP server for the updated tool list. [Pinned files](src/a_toolbox/models.py) · [Voice and engine comparison](docs/evaluation/narration.md)

Try asking, “Read `tests/fixtures/narration/notice.txt` in Michael's voice, then give me the WAV and an SRT for it.” The agent calls `text_to_speech` with `voice="michael"`, then passes `output.path` to `media_generate_subtitles`. Omit `voice` for Heart. Both presets read US English and support common times, prices and abbreviations.

## Remove a photo background

Enable the optional CPU runtime and install its 95 MB model once. From the project root, run

```sh
uv sync --locked --inexact --extra matting --extra documents
uv run --no-sync a-toolbox models install birefnet-lite-matting-768
uv run --no-sync a-toolbox tasks
```

For a disconnected machine, copy the pinned `birefnet-lite-matting-768-fp16.onnx` to disk and append `--from-file /path/to/birefnet-lite-matting-768-fp16.onnx` to the install command. Both routes verify its SHA-256. Reconnect the agent after setup. Image resizing needs only Pillow. [Pinned model file](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/birefnet-lite-matting-768-fp16.onnx)

Try asking, “Remove the background from `tests/fixtures/matting/mug.jpg`, then make a 320-pixel version for a product listing.” The agent passes the returned PNG path to `image_resize`. Background removal preserves the displayed dimensions and never makes an already-transparent pixel more opaque. The tool was tested on portraits and single opaque products. Transparent objects, overlapping subjects and color spill around hair need separate evaluation. [Local comparison and resource use](docs/evaluation/matting.md)

## Caption a video and inspect its cuts

Cut detection uses the local FFmpeg build. For subtitles, install whisper.cpp with `whisper-cli` on PATH, or give its executable path in the operator configuration. Then install the qualified 59.7 MB model once. [whisper.cpp installation and binaries](https://github.com/ggml-org/whisper.cpp#quick-start) · [Engine comparison](docs/evaluation/spoken-video.md)

```sh
uv run --no-sync a-toolbox models install whisper-base-q5_1
uv run --no-sync a-toolbox tasks
```

For an offline installation, append `--from-file /path/to/ggml-base-q5_1.bin` to the install command. Both routes check the pinned byte count and SHA-256. The installer uses the user's local application-data directory. To use a different location, set `models.directory` in the project configuration. The smaller tested option is `whisper-tiny-q5_1` (32.2 MB). Install that name and set `models.speech = "whisper-tiny-q5_1"` to select it. Restart the MCP connection after setup. [Pinned model files](https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1)

For higher transcription accuracy, install `whisper-small-q5_1` (190.1 MB) and set `speech = "whisper-small-q5_1"` under `[models]`. Small improved all six languages in the local comparison. Base is the default for existing and new installations. A subtitle job has a default 900-second timeout. An explicit `limits.timeout_seconds` also applies to subtitles unless you set `limits.subtitle_timeout_seconds`. Give the MCP client a matching tool timeout. [Speech measurements and limitations](docs/evaluation/long-subtitles.md)

Try asking your agent, “Caption `tests/fixtures/spoken/briefing.mp4`, list its cuts, and show me the first frame of the second shot.” The second shot begins at 4 seconds. The cut list and subtitles are separate files. Each cut includes its zero-based frame index, exact presentation tick and playback time in milliseconds. Subtitles preserve a delayed audio track's offset from the first displayed frame. Silent audio returns `no_speech`, and video without an audio track returns `no_audio`.

## Configure a workspace

The launch directory is the default workspace. The `serve`, `tasks` and `status` commands also accept `--workspace`. File tasks take a workspace-relative source path. The runtime validates the path and snapshots the input. Every export is checked and published atomically to `exports/<job-id>/<filename>`. A retry receives a new job ID.

An optional `.a-toolbox.local.toml` in the launch directory selects providers, executables and limits. Relative executable paths in an operator-supplied config are resolved against that file's directory. Omit the `engines` section to use executables found on PATH or the standard Windows Writer installation.

```toml
enabled = ["image", "media", "documents", "download", "html", "library"]

[limits]
timeout_seconds = 90
subtitle_timeout_seconds = 900
max_input_bytes = 268435456
max_download_bytes = 167772160
max_output_bytes = 134217728
max_pixels = 40000000
```

Use `engines.ffmpeg`, `engines.ffprobe`, `engines.chromium`, `engines.deno`, `engines.whisper-cli` and `engines.soffice` for custom installations. Each server runs one export at a time. A concurrent request gets a retryable `busy` error. The other common error codes include `invalid_range`, `unsupported_format`, `dependency_unavailable`, `size_limit` and `timeout`. Self-contained office packages with macros, external relationships (including external hyperlinks) or linked objects receive `external_content`. Engine processing runs locally under the user's OS permissions.

## Add a plug-in

When choosing a framework, engine or model for a plug-in, compare current releases, independent community validation and performance on the intended local workload. [Technology selection criteria](docs/technology-selection.md)

The example is a separately installable package that counts lines and Unicode characters in a UTF-8 file and exports JSON. Install it into the toolbox environment, then add `"text_stats"` to the config's `enabled` list. Reopen the catalog and restart the MCP server to discover `text_count`. [Example provider](examples/text-stats)

```sh
uv pip install ./examples/text-stats
uv run --no-sync a-toolbox tasks
```

Interface major 1 uses the `a_toolbox.providers` Python entry-point group. The entry point names a packaged JSON descriptor containing operation IDs, display fields, input schemas, format mappings and a handler. A provider can list executable names in `required_engines`. The operator can supply paths in `[engines]`, and the worker receives the resolved paths in `context.engines`. The registry checks required engines and imports enabled handlers in a separate process.

On a call, the worker passes the operation, source snapshot, output path, validated parameters and limits to the trusted handler. The handler writes and reopens its candidate and returns a `Product`. The runtime owns publication. [Descriptor](examples/text-stats/a_toolbox_text_stats/provider.json) · [Handler](examples/text-stats/a_toolbox_text_stats/__init__.py) · [Runtime contract](src/a_toolbox/contracts.py)

## Run the checks

```sh
uv sync --locked --extra test --extra matting --extra narration --extra download --extra html
uv run --no-sync python -m pytest -q
uv run --no-sync python tests/acceptance.py
uv run --no-sync python tests/acceptance_conversions.py --repeats 2 --near-limits
uv run --no-sync python tests/acceptance_download.py --setup-only
uv run --no-sync python tests/acceptance_html.py
```

The regular suite skips engine-dependent checks when the corresponding task is unavailable. Set `ATOOLBOX_REQUIRE_ALL=1` to require those engines and the speech recognition, narration and image models. `tests/acceptance.py` uses the project's MCP launch command and writes verified examples into this workspace's `exports/`. The conversion check uses the same launch command in a temporary workspace. It exercises each direction, chains the output into another tool and checks the source hashes. Add `--installed --with-v1` to qualify an installed wheel alongside the separately installed text-stats example. Installing Poppler's `pdftoppm` enables the page-layout comparison in the document tests. [Engine evaluation](docs/evaluation/engine-fit.md) · [Compatibility record](docs/evaluation/compatibility.md)

Run `python tests/acceptance_download.py --installed` from an environment with the download and image extras, FFmpeg and Deno to exercise an installed package against the public trailer. The check follows the returned path through frame extraction and resizing. [Download qualification](docs/evaluation/video-download-release.md)

Run `python tests/acceptance_html.py --installed` with the html and image extras, Chromium, FFmpeg and ffprobe to verify a local render and its midpoint frame. Add `--catalog-browser /path/to/chromium` to exercise filename search and language switching in the installed library. [HTML qualification](docs/evaluation/html-animation.md)

Original code, documentation and fixtures are licensed under Apache-2.0. [License](LICENSE) · [Third-party components](THIRD_PARTY.md)
