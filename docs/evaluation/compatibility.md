# Local compatibility record

## 0.4.1 format conversion

Four agent tools cover eight directions across JPEG/PNG, WAV/FLAC, MP4/MOV and editable DOCX/ODT. Each direction has its own installation check, supported input profile and expected losses. The release record includes the platform matrix, fidelity checks, first and repeat call measurements, offline installation and version-1 plug-in results. Earlier sections below describe the versions tested at the time. [Format conversion qualification](format-conversion-release.md) · [Public MCP acceptance](../../tests/acceptance_conversions.py)

## Task library display languages

On 6 December 2026, the Task library displayed English, Simplified Chinese, Spanish, French, Japanese and Korean offline. A fresh browser profile opened in English with French browser preferences. Reopening the file restored Japanese and Korean selections. With local storage blocked, the page still switched languages. Searching for `字幕`, `자막`, `subtitulos` or `sous-titres` found the same English subtitle tool and retained its literal `language` argument. Search distinguished voiced Japanese kana and accepted decomposed Hangul. [Browser regression tests](../../tests/test_catalog_browser.py)

Chrome 158 on Windows displayed all six languages at 320, 390, 600, 768, 1024 and 1440 CSS pixels. Checks covered keyboard selection, focus, accessible control names, unclipped filter text, translated setup instructions and the English fallback with scripts disabled. The page made zero remote requests and produced zero console errors or warnings. The source distribution and wheel contained all 131 translations in each new pack. An offline wheel installation also displayed the independently installed text-counting example in Chinese, Japanese and Korean. [Standalone example](../design/supported-tasks.html) · [Translation guide](../translations.md)

## Offline Task library

On 6 December 2026, the generated HTML and a fresh connection using the project's Codex configuration reported the same eight ready exports. Searching for `MP4` or `clips/rough cut.MP4` found frame extraction, cut detection and subtitles. In a separate wheel installation, enabling the independently packaged text example added a ninth task. Selecting **Text** and **Ready** found its `text_count` tool and parameters. [Browser interaction tests](../../tests/test_catalog_browser.py) · [Example plug-in](../../examples/text-stats)

Chrome 158 on Windows displayed the local file at eight widths from 320 to 1440 CSS pixels with networking disabled. At each width, all eight disclosures had accessible names and the page fit horizontally. Keyboard checks covered skipping to search, opening and closing a task, and clearing filters. With JavaScript disabled, the native disclosures still opened. A synthetic 160-task library exercised combined search, input-type and availability filters. The browser recorded zero remote requests and zero script errors. [Example library](../design/supported-tasks.html)

## 0.4.0 English narration

On 6 December 2026, the configured project MCP server listed eight ready exports and `toolbox_status`. Fourteen offline calls exercised all eight tasks. Heart rendered the 23-word notice in 1.80 s on the reference Windows CPU. Its 409,244-byte WAV contained 204,600 mono, 16-bit samples at 24 kHz (8.525 s). Passing the returned path to `audio_trim` produced exactly 36,000 samples for the first 1.5 s. The subtitle tool in the running Codex chat recovered the original words in four timed cues. A separate project connection rendered the same notice with Michael in 2.40 s, producing 228,600 samples (9.525 s). [Acceptance client](../../tests/acceptance.py) · [Original notice](../../tests/fixtures/narration/notice.txt)

The offline wheel installation showed the runtime setup hint on core-only installation, then the model install command once the narration extra was present. After importing the pack, the wheel exposed and ran narration with both FFmpeg binaries unavailable. Both voices reproduced their benchmark notice WAVs byte for byte. Online download, import from the upstream file layout, and import of a portable ZIP all produced the same 93,409,577-byte pack with SHA-256 `dc10d884d837fb84df4963bf13d87c86a43a65e2b976902da5595f2d05265911`. [Installation checks](../../tests/test_models.py) · [Model comparison](narration.md)

All 80 tests passed on both CPython 3.11.16 and 3.13.15 on Windows x64 with every export required. Chrome displayed eight ready rows at 1280 and 360 CSS pixels, with four column headers, eight row headers, zero horizontal overflow and zero remote requests or JavaScript errors. The existing chat’s connection had negotiated the previous seven export tools at startup. A fresh connection using the same project discovered all eight. Linux, macOS and listener-rated voice quality remain unqualified. [Catalog checks](../../tests/test_catalog.py) · [Repeated-speech timing](spoken-video.md)

## 0.3.0 background removal

On 5 December 2026, all 66 tests passed with all seven export tasks required on Windows x64 under CPython 3.11.16 and 3.13.15. The project MCP acceptance client ran the stdio command configured in the existing Codex project. Eleven calls exercised all seven tasks with installed weights, uv offline and unreachable HTTP and HTTPS proxies. The 640 × 512 product cutout took 3.24 s, and the 320 × 256 resize took 0.14 s. Both outputs preserved the opening in the mug handle. The source retained its SHA-256. [Acceptance client](../../tests/acceptance.py) · [Model comparison and limits](matting.md)

The pinned 95,043,507-byte ONNX graph installed from Hugging Face into an empty cache and from a local file. Both installations matched the published SHA-256. The installer tests cover interrupted transfers, full-response fallback, incorrect ranges and a failed replacement leaving the previous file intact. A clean wheel install showed the cutout's setup hint. Installing the matting extra enabled resizing and displayed the missing-model command. After importing the model, two fresh workers exported byte-identical mug PNGs in 3.46 and 3.43 s. [Installer checks](../../tests/test_models.py) · [Cutout regression tests](../../tests/test_matting.py)

The installed wheel also exported a real portrait and a controller photograph through MCP. Every alpha byte in both exported PNGs matched the corresponding benchmark prediction. Chrome displayed seven ready rows and four column headers at viewport widths of 1280 and 360 CSS pixels. The offline file page fit both widths and reported zero remote requests and runtime errors. Qualification covers this Windows CPU. Fresh-chat natural-language discovery, other operating systems and first-time user trials remain open.

## 0.2.0 spoken-video milestone

On 5 December 2026, all 52 tests passed with all six tasks required on Windows x64 under both CPython 3.11.16 and 3.13.15. Two real stdio sessions using the project's Codex launch configuration produced byte-identical SRTs from the same 14-second video. They found both cuts, extracted the first frame of the second shot and completed the original image, audio and office exports. A separate clean wheel installation advertised the four media tools with only core Python dependencies and the local native engines. It also exported subtitles using the smaller Tiny pack. [Local measurements and engine pins](spoken-video.md) · [MCP acceptance run](../../tests/acceptance.py)

The generated catalog displayed six ready task rows and four column headers in Chrome at viewport widths of 1280 and 360 CSS pixels. It fit both widths with browser networking disabled and recorded zero remote requests and zero runtime errors. A live model download, checksum-verified file import and a fresh source distribution and wheel build also passed. The speech qualification covers short English clips on this Windows CPU.

## 0.1.0 local exports

On 5 December 2026 the development checkout produced six files using the command declared in its project MCP configuration. A client in the existing Codex project initialized a real stdio session, listed tools, requested each export and reopened the result. The same client passed the frame path verbatim to the image tool. The active chat had started before server registration and did not expose the new tool namespace. Fresh-chat, natural-language discovery and the five-person trial are outstanding. [Reproducible acceptance run](../../tests/acceptance.py) · [Project MCP configuration](../../.codex/config.toml)

| MCP call | Verified output | Elapsed |
| --- | --- | --- |
| Resize the portrait to 1600 px | 1200 × 1600 JPEG after orientation, 32,881 bytes | 0.24 s |
| Trim the WAV from 5000 to 15000 ms | 480,000 mono samples at 48 kHz, 16-bit PCM. The seven-second marker starts at output sample 96,000. | 0.22 s |
| Extract the frame at 12000 ms | 800 × 450 PNG of zero-based frame 300, reported at 12000 ms | 0.23 s |
| Resize that returned PNG to 640 px | 640 × 360 with marker 300 intact. The original MP4 and intermediate PNG retained their hashes. | 0.15 s |
| Export the DOCX | Two-page PDF, 27,329 bytes, table and embedded image on the first page | 13.25 s |
| Export the ODT | Two-page PDF, 27,281 bytes, expected second-page marker | 13.08 s |

Times cover individual MCP calls with a running server. Ordinary variations in PDF metadata, library versions or fonts can change byte counts. The fixture checks use content and geometry. The acceptance script rechecks all source hashes and prints the actual paths and engine versions on every run.

## Test environment

| Component | Observed version or setting |
| --- | --- |
| OS and development host | Windows 11 x64 build 26300, Codex desktop 26.1201.5006.0 |
| Python, MCP and image processing | CPython 3.11.16 and 3.13.15, MCP Python SDK 1.30.0, Pillow 13.0.0 |
| Media processing | FFmpeg and ffprobe 9.1 Gyan essentials |
| Document processing | LibreOffice Writer 26.8.3.1, pypdf 7.2.0, Poppler pdftoppm 26.11.0 |
| Fonts | Fixtures request Liberation Sans. On this Windows image both PDFs embedded ArialMT (system Arial 7.07). The reference pages use this observed substitution. |
| Browser | Chrome 158.0.8127.38, separate headless profile, file URL, offline at 1280 px and 360 px |

Both viewport widths exposed four accessible column headers and four task row headers. Document width matched viewport width. The page made zero HTTP requests during navigation and produced zero runtime errors. The catalog is a snapshot. Rerunning the tasks command refreshes it.

## Reliability and installation checks

- With all engines required, the complete 37-test suite passed on CPython 3.11.16 and again on 3.13.15 on this Windows host. Both runs covered 96 kHz PCM input, a broken image dependency and recovery from a simulated full destination.
- The mixed-format suite covers EXIF rotation, alpha, no enlargement, decoded MP3 sample equality, variable-rate video, invalid ranges, corrupt documents, layout against the reference PNGs, and conversion while another private Writer session remains open. A loopback HTTP listener saw zero requests for a rejected document with a linked image.
- Timeout, cancellation during source copying, MCP cancellation, stdio disconnect, concurrent calls, oversized and partial output, redirected workspace directories and restart recovery have automated checks. Staging is cleaned and a subsequent call succeeds. The runtime defaults are 90 seconds per job, 256 MiB input, 128 MiB output and 40 million pixels. The DOCX took 13.25 s in the final run and 18.19 s in an earlier run. Production workload limits remain to be characterized.
- With the media and Writer paths unavailable, only image resizing and status were advertised. Installing and enabling the independent text example exposed `text_count` in both the catalog and MCP. The extension's exported counts were opened and checked. Malformed or conflicting descriptors produced a visible diagnostic and left unrelated tasks usable. [Provider example](../../examples/text-stats)
- A fresh virtual environment installed the wheel and image extra from a warm local package cache in 0.90 s. It successfully discovered the image provider with the native engines unavailable and ran the text extension from its separate wheel. This timing excludes interpreter installation and native-engine setup.
- This initial qualification used the local Windows installation. It left macOS, Linux, public distribution and installation by a first-time user for later trials.

The first-use trial calls for five people to find the DOCX-to-PDF task, identify its availability and request the mixed exports in plain language. Record prerequisite installation time separately. The proposed target is four of five users completing the tasks within ten minutes after setup. No participant results have been collected. [Approved release criteria](../superpowers/specs/2026-12-05-local-asset-exports-design.md)
