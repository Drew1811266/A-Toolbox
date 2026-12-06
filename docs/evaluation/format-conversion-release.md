# A-Toolbox 0.4.1 format conversion qualification

**6 December 2026.** The first conversion release covers JPEG ↔ PNG, WAV ↔ FLAC, MP4 ↔ MOV and editable DOCX ↔ ODT. The gates below check the public MCP tools, their offline task listings and their outputs. The engine comparison records the alternatives considered for these workloads. [Integration plan](../superpowers/plans/2026-12-06-format-conversion.md) · [Engine evaluation](format-conversion.md)

## Direction discovery and compatibility

A synthetic provider accepted two targets for one input alias. The MCP result identified the selected output extension and MIME type, and the worker used the staged path supplied by the parent. Removing the FLAC encoder from the test build hid WAV → FLAC from the ready target choices while leaving FLAC → WAV available. Unsupported pairs, options and source signatures produced errors without publishing an output. [Route tests](../../tests/test_conversion_routes.py)

In the browser, searching for a JPEG filename selected JPEG as an input. Searching for a bare format matched either end of a conversion. Combining a format with the availability filter selected directions satisfying both criteria. A partially available tool showed how many directions were ready and which ones needed setup. The narrow-screen and offline language tests covered English, Simplified Chinese, Spanish, French, Japanese and Korean. [Catalog interactions](../../tests/test_catalog_browser.py)

The separately installed major-1 text-stats plug-in kept its original `path` schema. Its returned JSON contained the correct Unicode character and line counts, and its entry remained visible in the catalog. The package version for this release is in the 0.4 series to satisfy the existing example wheel's `>=0.1,<0.5` requirement. [Example plug-in](../../examples/text-stats)

Writer exercises both named filters on disposable documents in private profiles. Each result must have the exact target package type and the expected text in a document paragraph. A spreadsheet renamed `.odt` and a Word template renamed `.docx` both failed qualification. On the Windows reference installation the two live trials took 14.77 s on first use and the next inventory in the same process reused the result in 0.006 s. The exact discovery-stage commit passed 108 tests on CPython 3.13.15. [Filter fixtures](../../tests/test_conversion_routes.py) · [Native qualification](../../src/a_toolbox/writer_probe.py)

## Image fidelity

Pillow 13.0.0 produced a 3000 × 4000 PNG from the EXIF-rotated JPEG. Its reopened RGB pixels matched the oriented source byte for byte. The transparent reference PNG required a matte and produced a 1200 × 600 JPEG at quality 90 with 4:4:4 chroma sampling. The acceptance bound is two levels of mean absolute error per channel on a 0–255 scale. A separate MCP run converted a 39.5-megapixel grayscale PNG under the default 40-million-pixel limit. The JPEG reopened at 7900 × 5000 pixels and the input hash was identical after both calls. [Image regression tests](../../tests/test_image_conversion.py) · [MCP acceptance](../../tests/acceptance_conversions.py)

The matted reference measured 0.00765 red, 0.00481 green and 0.91579 blue levels of mean error. Fully opaque RGBA needs no matte. A transparency key in a grayscale or RGB PNG requires a matte only when a pixel uses the key. The conversion checks the original bit depth and color declarations before decoding. It preserves a qualified embedded sRGB profile and rejects explicit wide-gamut, linear or HDR color outside the image contract. PNG can declare these characteristics separately from an ICC profile. [PNG color specification](https://www.w3.org/TR/png-3/#cICP-chunk) · [Color and transparency checks](../../src/a_toolbox/providers/image_conversion.py)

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

Both native starting formats retained the mixed-script marker `中文文件 かな 한글` in the editable XML and on the second PDF page. The Windows fixture used Malgun Gothic and the Debian fixture used Noto Sans CJK KR. Across the eight Windows page comparisons for the ordinary and mixed-script documents, every ink pixel had a matching pixel within the one-pixel tolerance. The existing PDF export also rendered a document with the neutral XML base `./` and its internal picture. [Mixed-script and compatibility tests](../../tests/test_document_conversion.py)

## Qualification environments

| Platform | Interpreter and engines | What was exercised |
| --- | --- | --- |
| Windows 11 Pro x64, build 26300, AMD Ryzen 9 9950X | CPython 3.13.15 and 3.11.16, Pillow 13.0.0, Gyan FFmpeg/ffprobe 9.1 essentials, Writer 26.8.3.1, Poppler 26.11.0 | Project-configured stdio MCP, native engines, all existing task families, and the local Task library in Chrome 158.0.8127.38. |
| Debian 13.8 x86-64 in Docker Desktop on WSL2 | CPython 3.13.18, Pillow 13.0.0, Debian FFmpeg/ffprobe 7.1.6, Writer 26.8.3.1, Poppler 25.03.0 | An unprivileged user, an installed wheel, distribution-native engines and only the loopback network interface. Fixtures use Liberation Sans and Noto Sans CJK KR. |
| macOS | Qualification pending | The commands below can be used on a Mac with local FFmpeg, Writer and Poppler. |

Windows and Linux used MCP 1.30.0 and pypdf 7.2.0. The Python wheel uses the operator’s installed native engines and model packs. The release keeps the project’s existing dependency set. [Locked Python environments](../../uv.lock) · [Native artifact provenance](engine-fit.md) · [Third-party inventory](../../THIRD_PARTY.md)

## Reproducing the checks

Install the locked image, documents and test extras, then configure local FFmpeg, ffprobe and LibreOffice Writer. The checkout command exercises the launch declaration used by Codex. The installed-package command runs the interpreter’s installed server from the same test client. For the last command, install the separately packaged `a-toolbox-text-stats` example in the same virtual environment. [Project configuration](../../.codex/config.toml) · [Example plug-in](../../examples/text-stats)

```sh
python tests/acceptance_conversions.py --repeats 2 --near-limits
python tests/acceptance_conversions.py --installed --with-v1 --repeats 2 --near-limits
```

The client uses a temporary workspace, hashes every source before and after conversion, checks actual target content, and passes the returned paths into resizing, trimming, frame extraction and PDF export. A second server configured with missing native executables checks that image conversion stays available and that media and document directions report setup instructions. Timeout, cancellation, process-tree cleanup, output limits, retry and atomic publication have separate regression tests. [MCP acceptance](../../tests/acceptance_conversions.py) · [Job and retry tests](../../tests/test_worker.py) · [Disconnect tests](../../tests/test_disconnect.py)
