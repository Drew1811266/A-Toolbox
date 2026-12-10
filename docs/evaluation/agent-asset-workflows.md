# Agent asset workflows

## File inspection

Evaluated 10 December 2026 on Windows x64 with Python 3.13.15, FFmpeg/ffprobe 9.1, Pillow 13.0.0 and pypdf 7.2.0. A file extension selects an allowlisted local parser. The report records what that parser found. For a directed conversion, the worker applies the existing conversion profile and only suggests targets currently available in the installed registry. The export itself still verifies the encoded output.

| Candidate | Decision |
| --- | --- |
| FFmpeg/ffprobe 9.1 | Reuse the engine that A-Toolbox already uses for stream-copy verification. The same local demuxer and playback checks decide whether to offer MP4 ↔ MOV. ffprobe provides machine-readable stream indexes, codecs, dimensions and channel counts. [ffprobe manual](https://ffmpeg.org/ffprobe.html) · [Existing packet and timing evaluation](format-conversion-release.md) |
| Pillow 13.0.0 and pypdf 7.2.0 | Reuse the installed readers. Pillow supplies dimensions, frame counts and transparency. pypdf reads the PDF page tree without rendering each page. An editable Office package uses the existing document preflight. [Pillow image API](https://pillow.readthedocs.io/en/stable/reference/Image.html) · [pypdf documentation](https://pypdf.readthedocs.io/en/stable/) |
| MediaInfo | A mature alternative for a broader technical metadata report. Adding its runtime would still require the project's current packet, timing and playback checks to decide whether A-Toolbox can convert the movie. Revisit for additional metadata requested by agents. [MediaInfo](https://mediaarea.net/en/MediaInfo) |

The reference film reported H.264 and AAC with MOV as a candidate target. Duplicating its audio stream removed MOV from the candidates and preserved frame extraction. An RGBA PNG required a matte for JPEG. A grayscale PNG with an alpha channel reported its transparency and correctly excluded the unqualified conversion. A PNG renamed to JPG failed validation. The agent could extract a one-page PDF, while a 251-page PDF reported its page count and the 250-page extraction limit. An ODT was identified and removing ffprobe produced a setup error for media inspection. [Tests](../../tests/test_asset_inspect.py)

## Folder snapshots

The search worker receives a private copy of supported files in the selected folder. Each request shares one input byte budget across the collection and admits at most 256 matching files and 10,000 directory entries. Hidden entries and linked directories are skipped. Searching the workspace root skips prior exports, and selecting the exports directory searches previous results. Cancellation waits for the copy to stop before removing its staging files.

The focused Windows checks passed the root and nested folder cases, excluded directories, combined byte limit and existing operator timeout behavior. Windows denied test creation of a symbolic link under this account. [Tests](../../tests/test_folder_snapshots.py)

## Workflow evidence

* The two text pages and one scanned page in the mixed catalog kept both neighboring products paired with their own prices. A separate encrypted PDF produced the expected error. [PDF methods and evidence](cited-pdf.md)
* Each speech pack processed the same twelve FLEURS recordings. A continuously voiced, repeated 30-minute Japanese fixture completed in 86.22 seconds on the reference Windows CPU. [Six-language measurements](long-subtitles.md)
* Text hits reopened page 2 and the 5.250-second SRT cue in the installed-interface fixture. Three visual queries each placed their correct subject first. The video frame returned for the suitcase query reopened in the second shot. [Search methods, inputs and measurements](asset-search.md)

## Distribution checks

The release checks installed the wheel and source archive into separate environments on each of these configurations. Each installation launched the `a-toolbox` console script and a real MCP stdio client. The CLI-generated catalog opened in an offline Chromium browser, where all four tools were selectable in English, Simplified Chinese, Spanish, French, Japanese and Korean. The same checks also passed through the MCP launch command in this project's Codex configuration. [Installed CLI and MCP acceptance](../../tests/acceptance_asset_workflows.py)

| Environment | Checks passed for both distributions |
| --- | --- |
| Windows x64, Python 3.11.16 | Inspected H.264/AAC streams, extracted native and scanned prices, found a PDF page and an SRT cue, ranked a suitcase image first, generated an English SRT and searched its text. |
| Windows x64, Python 3.13.15 | Passed the same four workflows and six-language catalog checks using the operator's local engines and model store. |
| Debian 13 x86-64, Python 3.13 | Passed the same workflows and catalog checks with the container network disabled, a read-only model store and whisper.cpp built from the `v1.9.6` source tag. The eight folder and timeout regressions also passed, including skipping a symlink to a directory outside the workspace. |

The full Windows run passed 521 tests in 579.89 seconds. Windows skipped four POSIX process-group tests and one symlink-creation test. A separate run of the final image, document and visual search checks passed all nine cases, including grayscale transparency, the PDF page limit and one-hour frame timestamps. The wheel and source distribution contain the same 56 application files as the tested checkout.

To repeat the project checks, run `python tests/acceptance_asset_workflows.py --project --config .a-toolbox.local.toml --ocr --visual --speech --catalog-browser <chromium-executable>` in an environment with the documented extras, engines and packs. To check an installed distribution, use its Python executable and omit `--project`. [Workflow and model setup](../../README.md#inspect-read-and-search-local-assets)
