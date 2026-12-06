# A-Toolbox 0.4.1 format conversion qualification

**6 December 2026.** The first conversion release covers JPEG ↔ PNG, WAV ↔ FLAC, MP4 ↔ MOV and editable DOCX ↔ ODT. The gates below check the public MCP tools, their offline task listings and their outputs. The engine comparison records the alternatives considered for these workloads. [Integration plan](../superpowers/plans/2026-12-06-format-conversion.md) · [Engine evaluation](format-conversion.md)

## Release checks

- The complete Windows suite passed **242 of 242 tests on CPython 3.11.16** and **242 of 242 on CPython 3.13.15**, with `ATOOLBOX_REQUIRE_ALL=1`. The runs took 550.70 s and 547.77 s, respectively. This configuration requires all twelve export tools, including the existing model-backed tasks. [Qualification switch](../../tests/conftest.py) · [Suite](../../tests)
- A fresh connection using this repository’s Codex launch command reported **12 ready export tools** plus `toolbox_status`. It ran all eight conversion directions and passed the returned paths to image resizing, audio trimming, video frame extraction and PDF export. A separate 14-call run exercised all eight pre-existing export tools. [Project launch declaration](../../.codex/config.toml) · [Conversion acceptance](../../tests/acceptance_conversions.py) · [Existing tool acceptance](../../tests/acceptance.py)
- An offline Debian installation of the wheel passed **193 conversion, compatibility and runtime regression tests**. The installed MCP client also ran all eight directions twice, the four downstream operations, near-limit inputs, an independently installed version-1 plug-in and missing-engine cases. The source fixture manifest matched before and after. [Test suite](../../tests) · [Platform details](#qualification-environments)
- Chrome rendered all four conversion disclosures in each of the six display languages at **320, 390, 600, 768, 1024 and 1440 CSS pixels**. Keyboard disclosure, filename filtering and narrow layouts worked with the network disabled. The page made zero remote requests and produced zero uncaught exceptions or console warnings. [Browser regressions](../../tests/test_catalog_browser.py) · [Standalone example](../design/supported-tasks.html)

The **128,407-byte** `a_toolbox-0.4.1-py3-none-any.whl` has SHA-256 `b2f737f2c07b708d4e402aeaf6d0d46aa95dea9af347e752b608c202fd8de299`. Two local builds with `SOURCE_DATE_EPOCH` fixed to midnight UTC on the release date produced that same digest. The wheel includes the Apache-2.0 license, third-party notices and all six offline display languages. The source distribution also includes the project MCP configuration, tests and fixtures, example plug-in and development documentation. The archive’s own acceptance client exercised the installed server in a temporary checkout using those bundled fixtures. [Packaging configuration](../../pyproject.toml) · [Source manifest](../../MANIFEST.in)

## Direction discovery and compatibility

A synthetic provider accepted two targets for one input alias. The MCP result identified the selected output extension and MIME type, and the worker used the staged path supplied by the parent. Removing the FLAC encoder from the test build hid WAV → FLAC from the ready target choices while leaving FLAC → WAV available. Unsupported pairs, options and source signatures produced errors without publishing an output. [Route tests](../../tests/test_conversion_routes.py)

In the browser, searching for a JPEG filename selected JPEG as an input. Searching for a bare format matched either end of a conversion. Combining a format with the availability filter selected directions satisfying both criteria. A partially available tool showed how many directions were ready and which ones needed setup. The narrow-screen and offline language tests covered English, Simplified Chinese, Spanish, French, Japanese and Korean. [Catalog interactions](../../tests/test_catalog_browser.py)

With both the FLAC encoder and WAV muxer missing, a search for `interview.flac` identified the WAV muxer needed for FLAC → WAV. Searching for `interview.wav` identified the FLAC encoder. The unfiltered task directed the reader to its per-direction setup information. Direct MCP calls returned the same direction-specific guidance. The filename and reset checks passed in all six display languages. [Discovery and runtime checks](../../tests/test_conversion_routes.py) · [Browser checks](../../tests/test_catalog_browser.py)

The separately installed major-1 text-stats plug-in kept its original `path` schema. Its returned JSON contained the correct Unicode character and line counts, and its entry remained visible in the catalog. Both platforms used the same independently built 0.1.0 plug-in wheel from the pre-conversion source at `a2260d1`, SHA-256 `f0e6814e1ddda972373db5904c6cf88b989d0cc59d46f61600477376f67bcc7e`. Version 0.4.1 satisfies that wheel’s existing `>=0.1,<0.5` requirement. [Example plug-in](../../examples/text-stats)

Writer exercises both named filters on disposable documents in private profiles. Each result must have the exact target package type and the expected text in a document paragraph. A spreadsheet renamed `.odt` and a Word template renamed `.docx` both failed qualification. On the Windows reference installation the two live trials took 14.77 s on first use and the next inventory in the same process reused the result in 0.006 s. The exact discovery-stage commit passed 108 tests on CPython 3.13.15. [Filter fixtures](../../tests/test_conversion_routes.py) · [Native qualification](../../src/a_toolbox/writer_probe.py)

## Image fidelity

Pillow 13.0.0 produced a 3000 × 4000 PNG from the EXIF-rotated JPEG. Its reopened RGB pixels matched the oriented source byte for byte. The transparent reference PNG required a matte and produced a 1200 × 600 JPEG at quality 90 with 4:4:4 chroma sampling. The acceptance bound is two levels of mean absolute error per channel on a 0–255 scale. A separate MCP run converted a 39.5-megapixel grayscale PNG under the default 40-million-pixel limit. The JPEG reopened at 7900 × 5000 pixels and the input hash was identical after both calls. [Image regression tests](../../tests/test_image_conversion.py) · [MCP acceptance](../../tests/acceptance_conversions.py)

The matted reference measured 0.00765 red, 0.00481 green and 0.91579 blue levels of mean error. Fully opaque RGBA needs no matte. A transparency key in a grayscale or RGB PNG requires a matte only when a pixel uses the key. The conversion checks the original bit depth and color declarations before decoding. It preserves a qualified embedded sRGB profile and rejects explicit wide-gamut, linear or HDR color outside the image contract. PNG can declare these characteristics separately from an ICC profile. [PNG color specification](https://www.w3.org/TR/png-3/#cICP-chunk) · [Color and transparency checks](../../src/a_toolbox/providers/image_conversion.py)

The two metadata fixtures contained EXIF/GPS, XMP and JPEG comments or PNG text. Each output removed those fields and retained the full compatible ICC profile byte for byte, including its identifying description and copyright. The returned properties report whether the source had a retained profile. Both the per-direction Task library text and the MCP result describe this behavior. [Metadata fixtures](../../tests/test_image_conversion.py)

All eight EXIF orientations preserved the expected grayscale and RGB pixels in separate runtime checks. The camera Adobe RGB and two-image HDR gain-map JPEG controls were rejected before publication. Their original bytes were intact and their private staging directories had been removed. [Camera and gain-map regressions](../../tests/test_image_conversion.py)

## Audio fidelity

The reference WAV contained 768,000 mono samples at 48 kHz. After WAV → FLAC → WAV the signed 16-bit samples had the original SHA-256, `b18233d9d550580f119ae0a46f529023af1e5998fd3c7daeec4511eebf2d0989`. A separate 96 kHz extensible WAV used distinct left and right samples to verify channel order. A compressed silent file exceeding the configured decoded-byte budget was rejected before publication. The worker verifies decoded bytes in bounded blocks. [Audio regression tests](../../tests/test_audio_conversion.py) · [PCM verification](../../src/a_toolbox/providers/audio_conversion.py)

A 125 MiB stereo PCM recording compressed to 47,454,112 bytes on Windows. The restored WAV contained the identical interleaved samples and a different container header. The output was 131,072,078 bytes, within the default 128 MiB output cap. [Near-limit acceptance inputs](../../tests/acceptance_conversions.py)

## Video playback fidelity

The 14-second reference contains 168 H.264 packets and 173 AAC packets. MP4 → MOV → MP4 retained the packet payloads, presentation times, decode times and durations. The independent decoded video and PCM audio hashes also matched. The audio begins at 1.186 s, plays for 11.064 s and ends at 12.250 s on the movie timeline. Without preserving the source edit, FFmpeg padded the audible interval by 8 ms even though the packet comparison passed. The worker verifies the supported edit controls and timescales and reopens the staged container after restoring the exact duration. [Video regression tests](../../tests/test_video_conversion.py) · [Stream verification](../../src/a_toolbox/providers/video_conversion.py) · [Container timing](../../src/a_toolbox/providers/movie_timing.py)

The fixtures also cover video-only variable frame rate, AAC priming, a 90-degree display rotation, non-square pixels and French video with English audio. The display geometry check accepts the equivalent full-frame aperture that MOV uses to express a 4:3 display. H.264 and AAC are copied with `-c copy`. Incompatible codecs, extra tracks, chapters and unqualified display controls produce a structured error. [Fixture sources](../../tests/fixtures/spoken/README.md)

A separately generated clip combined reordered B-frames, variable frame rate, −90° rotation, Japanese video tags and Spanish audio tags. Starting from native MP4 and native MOV reproduced the same packet and decoded-stream hashes. Files with extended regional language tags, nonstandard sound balance, unsupported graphics modes, matrix stereo and mid/side channel assignments were refused. Fragmented MP4 is outside the profile because its track headers can contain placeholder durations. [Video qualification cases](../../tests/test_video_conversion.py)

## Editable document fidelity

Each native Writer fixture produced an editable file in the opposite format and a two-page PDF through `document_to_pdf`. The editable checks compare the order of paragraphs, table rows and cells, image references and explicit page breaks. The picture in both reference documents retained its original SHA-256. The first page kept the two cells “Asset” and “Interview” and the picture. The second page kept its marker. LibreOffice can represent the same manual page break differently in DOCX and ODT, so verification compares the break’s position in the text. [Document checks](../../tests/test_document_conversion.py) · [Structure comparison](../../src/a_toolbox/providers/document_structure.py)

Use this editable profile for paragraphs, simple tables, embedded PNG/JPEG pictures and explicit paragraph page breaks. Resolve tracked changes and dynamic fields first. Documents with populated headers or footers, numbered lists, non-picture drawings, merged or calculated cells need a different editable profile. A manual page break applied to a table style can disappear in Writer’s editable export, so the provider rejects that case before running Writer. The fixed-layout `document_to_pdf` export remains available for self-contained documents. [Writer provider](../../src/a_toolbox/providers/documents.py)

The layout fixtures compare the source PDF with a rendering of its converted editable document using the same fonts on each machine. They check text and image placement on both pages at 72 dpi. Automatic line spacing in one exploratory ODT moved a CJK baseline by 3.9 points on import into DOCX. The fixed-spacing reference uses an explicit 18-point line height. Complex documents can paginate differently when Writer substitutes fonts or recalculates spacing. [Fixture and rendering checks](../../tests/test_document_conversion.py)

Package preflight accepted the reference DOCX and ODT at their exact expanded sizes of 828,012 and 5,125 bytes. Lowering the respective budget by one byte returned `size_limit`. In a separate test, cancellation after Writer acquired its private profile lock left zero staged jobs, profiles or new exports. Retrying on the same Runtime produced a verified ODT and the original DOCX hash stayed the same. [Package guard](../../src/a_toolbox/providers/documents.py) · [Worker lifecycle tests](../../tests/test_worker.py)

Both native starting formats retained the mixed-script marker `中文文件 かな 한글` in the editable XML and on the second PDF page. The Windows fixture used Malgun Gothic and the Debian fixture used Noto Sans CJK KR. Across the eight Windows page comparisons for the ordinary and mixed-script documents, every ink pixel had a matching pixel within the one-pixel tolerance. [Mixed-script tests](../../tests/test_document_conversion.py)

The existing PDF exporter also rendered a self-contained ODT with `xml:base="Pictures/"` on a text-only paragraph. For a picture referenced through an inherited base, preflight resolves the intended package entry and gives Writer a private copy with an ordinary relative path when the engine needs one. Scoped DOCX and ODT fixtures each contained a second picture to distinguish them. Both rendered PDFs contained the intended 80 × 40 image with all 3,200 RGB pixels equal to the original. External links and out-of-package references still returned `external_content`. Both source hashes stayed intact. [Scoped-reference regressions](../../tests/test_document_conversion.py) · [Package reference handling](../../src/a_toolbox/providers/document_paths.py)

## Qualification environments

| Platform | Interpreter and engines | What was exercised |
| --- | --- | --- |
| Windows 11 Pro x64, build 26300, AMD Ryzen 9 9950X | CPython 3.13.15 and 3.11.16, Pillow 13.0.0, Gyan FFmpeg/ffprobe 9.1 essentials, Writer 26.8.3.1, Poppler 26.11.0 | Project-configured stdio MCP, native engines, all existing task families, and the local Task library in Chrome 158.0.8127.38. |
| Debian 13.8 x86-64 in Docker Desktop on WSL2 | CPython 3.13.18, Pillow 13.0.0, Debian FFmpeg/ffprobe 7.1.6, Writer 26.8.3.1, Poppler 25.03.0 | An unprivileged user, an installed wheel, distribution-native engines and only the loopback network interface. Fixtures use Liberation Sans and Noto Sans CJK KR. |
| macOS | Qualification pending | The commands below can be used on a Mac with local FFmpeg, Writer and Poppler. |

Windows and Linux used MCP 1.30.0 and pypdf 7.2.0. The Python wheel uses the operator’s installed native engines and model packs. The release keeps the project’s existing dependency set. [Locked Python environments](../../uv.lock) · [Native artifact provenance](engine-fit.md) · [Third-party inventory](../../THIRD_PARTY.md)

## Measuring the installed tools

The acceptance client opens a new stdio server and measures discovery, including native engine probes. After discovery, it times two successive calls with the same input and verifies a distinct published file for each. Each conversion starts its own worker. Call times include input staging, engine execution, verification, publication and the MCP response. The operating system’s file cache is shared between calls. Peak MiB is the largest sampled sum of resident memory across the server, worker and engine processes, polled every 40 ms. Shared memory can be counted in more than one process and a short-lived peak can fall between samples. [Measurement client](../../tests/acceptance_conversions.py)

The large image exercises the 40-million-pixel limit. The large stereo recording approaches the 128 MiB output limit when decoded to WAV. The 255 MiB MP4 contains a legal space reservation for editing and tests input staging near the 256 MiB limit. Its encoded program is 14 seconds long. The ordinary video fixture measures the same stream-copy work without the reservation. [Input construction](../../tests/acceptance_conversions.py)

Fresh-server discovery took 18.711 s on Windows and 1.935 s on Debian. Both installed environments exposed all eight conversion directions. The table gives first and repeat seconds for each conversion and the larger sampled memory peak. Where input byte counts differ, the Windows size is listed first. These are single-host measurements with two calls per input.

| Input → target | Input bytes | Win output bytes | Win seconds | Win peak MiB | Linux output bytes | Linux seconds | Linux peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `portrait.jpg` → PNG | 193,986 | 47,779 | 0.349 / 0.352 | 201.7 | 47,784 | 0.385 / 0.381 | 166.5 |
| `alpha.png` → JPEG | 4,309 | 22,339 | 0.190 / 0.174 | 114.2 | 22,339 | 0.130 / 0.126 | 82.5 |
| `interview.wav` → FLAC | 1,536,044 | 13,119 | 0.344 / 0.340 | 132.1 | 12,594 | 0.367 / 0.388 | 146.1 |
| `interview.flac` → WAV | 13,119 / 12,594 | 1,536,078 | 0.330 / 0.338 | 131.8 | 1,536,078 | 0.388 / 0.352 | 138.6 |
| `briefing.mp4` → MOV | 108,345 | 108,396 | 0.349 / 0.321 | 131.5 | 108,395 | 0.355 / 0.349 | 142.1 |
| `briefing.mov` → MP4 | 108,396 / 108,395 | 108,345 | 0.326 / 0.334 | 124.0 | 108,344 | 0.354 / 0.349 | 141.3 |
| `brief.docx` → ODT | 37,305 | 15,710 | 15.508 / 14.976 | 710.9 | 14,695 | 0.773 / 0.761 | 342.1 |
| `brief.odt` → DOCX | 2,331 | 5,662 | 14.441 / 14.586 | 686.1 | 5,595 | 0.577 / 0.549 | 351.0 |
| `large.png` → JPEG | 50,619 / 50,611 | 649,333 | 0.240 / 0.226 | 148.4 | 649,333 | 0.280 / 0.258 | 143.0 |
| `large.wav` → FLAC | 131,072,044 | 47,454,112 | 1.061 / 1.085 | 140.9 | 46,982,137 | 1.560 / 1.545 | 148.0 |
| `large.flac` → WAV | 47,454,112 / 46,982,137 | 131,072,078 | 0.790 / 0.773 | 135.0 | 131,072,078 | 1.319 / 1.313 | 140.1 |
| `padded.mp4` → MOV | 267,386,880 | 108,396 | 0.425 / 0.429 | 132.3 | 108,395 | 0.488 / 0.415 | 141.9 |

## Reproducing the checks

Install the locked image, documents and test extras, then configure local FFmpeg, ffprobe and LibreOffice Writer. The checkout command exercises the launch declaration used by Codex. The installed-package command runs the interpreter’s installed server from the same test client. For the last command, install the separately packaged `a-toolbox-text-stats` example in the same virtual environment. [Project configuration](../../.codex/config.toml) · [Example plug-in](../../examples/text-stats)

```sh
python tests/acceptance_conversions.py --repeats 2 --near-limits
python tests/acceptance_conversions.py --installed --with-v1 --repeats 2 --near-limits
```

The client uses a temporary workspace, hashes every source before and after conversion, checks actual target content, and passes the returned paths into resizing, trimming, frame extraction and PDF export. A second server configured with missing native executables checks that image conversion stays available and that media and document directions report setup instructions. Timeout, cancellation, process-tree cleanup, output limits, retry and atomic publication have separate regression tests. [MCP acceptance](../../tests/acceptance_conversions.py) · [Job and retry tests](../../tests/test_worker.py) · [Disconnect tests](../../tests/test_disconnect.py)

For the Linux offline run, prepare the dependency wheels and native packages before disconnecting. Start a disposable unprivileged container with `--network=none`, create a fresh virtual environment and install from the local wheelhouse with `PIP_NO_INDEX=1`. Install the core wheel and the independently packaged plug-in, run `python -m pip check`, and execute the second command above. The qualification container exposed only the loopback interface. For the Windows runs, uv used its offline cache. [Locked dependencies](../../uv.lock) · [Installation instructions](../../README.md#open-the-task-catalog)
