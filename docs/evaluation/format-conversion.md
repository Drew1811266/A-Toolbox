# Choosing engines for file format conversion

**Evaluated 6 December 2026.** The target is a single user's offline workspace. The local feasibility checks supported using the existing Pillow, FFmpeg/ffprobe and LibreOffice Writer installations for eight initial conversion directions. libvips earned a second evaluation for large images. Pandoc is a candidate for a later structured-document plug-in. The release record covers the four tools through MCP, including supported input profiles, platform checks and limits. [Release qualification](format-conversion-release.md) · [Integration plan and format roadmap](../superpowers/plans/2026-12-06-format-conversion.md) · [Project selection criteria](../technology-selection.md)

## What the market offers

| Product | Evidence and lesson for A-Toolbox |
| --- | --- |
| CloudConvert API v2 | A hosted import/convert/export workflow. Its operations directory can filter by source format, destination format, engine and version, and return the options for that particular conversion. This is a useful design for discovery. A hosted implementation would require transferring the user's assets. [API introduction](https://cloudconvert.com/docs/getting-started/introduction) · [Operations directory](https://cloudconvert.com/docs/api-reference/operations) · [Microsoft Power Platform connector](https://learn.microsoft.com/en-us/connectors/cloudconvert/) |
| Zamzar API v1 | Its supported-conversions directory separates input types from possible targets across image, video, audio and document families. Its job API accepts a target format and supports retrieving the completed output. This is a second example of directed format support. Credentials and a network job conflict with the offline first release. [Supported conversions](https://developers.zamzar.com/formats) · [Job API](https://developers.zamzar.com/docs) |
| Aspose.Words for Python via .NET | A commercial embeddable document engine with separate load/save capabilities for formats including DOCX, ODT and PDF. It is a local alternative if a downstream deployment needs vendor-backed document fidelity. The commercial SDK has purchase and evaluation terms. A public plug-in depending on it would need its own distribution decision. [Format matrix](https://docs.aspose.com/words/python-net/supported-document-formats/) · [SDK licensing](https://docs.aspose.com/words/python-net/licensing/) |

These products were compared from vendor documentation. All test assets stayed on this machine. Vendor format counts were not used to infer quality, and no vendor latency or fidelity ranking was measured.

## Open-source candidates

Versions below are the stable releases visible at the evaluation date. Local engine builds, including the exact Writer revision, are recorded separately below. A downstream integration establishes use. Only the fixture runs in the next section measure performance or fidelity for this project.

| Candidate | Relevant capability and adoption | Decision for this project |
| --- | --- | --- |
| Pillow 13.0.0 | Python-native readers and writers for common still formats, with distinct rules for alpha, frames, palettes and metadata. Django's ImageField requires Pillow. [Release](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html) · [Format handbook](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html) · [Django integration](https://docs.djangoproject.com/en/6.1/ref/models/fields/#imagefield) | First-choice JPEG/PNG engine. Already installed by the image extra. Its normalized PNG matched the source pixels and was compact in our trial. Pillow uses the MIT-CMU license. [License](https://pillow.readthedocs.io/en/stable/about.html#license) |
| libvips 8.19.0 | Demand-driven image processing and a broad loader set make it a candidate for large and tiled images. Used by sharp. [Release](https://github.com/libvips/libvips/releases/tag/v8.19.0) · [Architecture, formats and LGPL-2.1-or-later license](https://www.libvips.org/) · [sharp](https://sharp.pixelplumbing.com/) | Locally tested on the same portrait. The default PNG filter was faster and produced a substantially larger file. At nearly equal file size, Pillow was faster on this fixture. Revisit with large photos and TIFFs, measuring peak memory, speed and size together. |
| ImageMagick 7.1.2-36 | Mature image command suite with explicit read/write modes per coder. Some formats require external delegates. It also provides coder and resource policies. [Release](https://github.com/ImageMagick/ImageMagick/releases/tag/7.1.2-36) · [Format table](https://imagemagick.org/formats/) · [Policy](https://imagemagick.org/security-policy/) · [License](https://imagemagick.org/license/) | Candidate for a specific unsupported format. Adding a delegate and another executable to every installation carries a cost. Qualify only the reader, writer and policy needed for that direction. Documentation comparison only. |
| FFmpeg and ffprobe 9.1 | Stream copy rewraps compatible packets without decoding and re-encoding. Transcoding is a separate operation. Containers can carry different stream types, and a build can omit codecs. HandBrake uses FFmpeg as a component. [Release](https://ffmpeg.org/download.html) · [Stream copy and stream selection](https://ffmpeg.org/ffmpeg.html#Streamcopy) · [Muxers](https://ffmpeg.org/ffmpeg-formats.html) · [HandBrake integration](https://github.com/HandBrake/HandBrake/blob/master/contrib/ffmpeg/module.defs) | Use the configured pair for audio and video. Probe the exact build and verify the media after writing. The tested Gyan build enables GPL components. FFmpeg licensing depends on the build configuration. Review the exact codecs and distribution terms before bundling any binary. [Upstream licensing](https://ffmpeg.org/legal.html) |
| HandBrake 1.11.2 | Its maintained encoding presets target MP4, MKV and WebM. The published output list excludes MOV. [Release](https://github.com/HandBrake/HandBrake/releases/tag/1.11.2) · [Features and output containers](https://handbrake.fr/features.php) | A reference for user-facing transcode presets. It does not supply the initial MP4 → MOV direction and would add a second media executable. Documentation comparison only. |
| LibreOffice 26.8.3 | Writer has named import and export filters for DOCX, ODT and PDF. Gotenberg uses headless LibreOffice for office-to-PDF conversion in another production-oriented integration. [Release](https://www.libreoffice.org/download/) · [Filter table](https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html) · [Gotenberg integration](https://gotenberg.dev/docs/libreoffice/convert) | Use Writer for editable office conversions. Reuse the existing package screening, isolated profile and PDF verification. Its layout depends on installed fonts. Keep the operator-installed engine and record the exact build and fonts at qualification. [LibreOffice licensing](https://www.libreoffice.org/licenses/) |
| Pandoc 3.14 | Its readers and writers convert via a structured document model. The manual explains what can be lost, including margins and some complex tables. Quarto uses Pandoc Markdown. [Release](https://github.com/jgm/pandoc/releases/tag/3.14) · [Conversion model](https://pandoc.org/MANUAL.html) · [Quarto](https://quarto.org/) | Good candidate for Markdown ↔ HTML and semantic export from office files. Add it as an optional executable when the structure-preservation suite passes. Keep Writer for the layout-sensitive path. PDF generation can require a separate engine. Documentation comparison only. [PDF engines](https://pandoc.org/MANUAL.html#creating-a-pdf) · [Pandoc license](https://pandoc.org/) |

A-Toolbox's Apache-2.0 license covers its own code and fixtures. Keep a qualified engine's version, source, build flags and artifact digest in the compatibility record. A codec's availability, the engine license and permission to redistribute a particular binary are separate checks. No new engine or model is required to install the proposed first milestone beyond the existing optional engines. [Current third-party inventory](../../THIRD_PARTY.md) · [Recorded native artifacts](engine-fit.md)

## What worked on the local fixtures

Windows 11 x64 build 26300, AMD Ryzen 9 9950X, CPython 3.13.15, Pillow 13.0.0, Gyan FFmpeg/ffprobe 9.1 essentials and LibreOffice 26.8.3.1 (build `861effc5289d539f15c4c18d1ba8579ffd78728b`). These are direct engine trials, upstream of the new MCP interface. Every tracked asset in the existing eight-file manifest retained its SHA-256. [Asset manifest](../../tests/fixtures/manifest.json) · [Speech/video fixture](../../tests/fixtures/spoken/README.md)

| Experiment | Observed result | Limit of the result |
| --- | --- | --- |
| JPEG → PNG and transparent PNG → JPEG | Applying EXIF orientation 6 made the 4000 × 3000 JPEG a 3000 × 4000 PNG with exactly equal normalized RGB bytes. Explicitly compositing the transparent 1200 × 600 graphic on white before JPEG encoding gave a white corner. At quality 90, 4:4:4, mean absolute errors were 0.008 red, 0.005 green and 0.916 blue on a 0–255 scale. | Demonstrates orientation and a declared transparency policy. Wide-gamut, animated, indexed and high-bit-depth cases still need their own fixtures. |
| WAV → FLAC → WAV | The restored recording contained all 768,000 mono samples at 48 kHz, 16-bit. The complete PCM hash matched (`b18233d9d550580f119ae0a46f529023af1e5998fd3c7daeec4511eebf2d0989`). | Covers this PCM profile. MP3/AAC/Opus encoder delay, resampling and lossy quality need separate tests. |
| MP4 → MOV → MP4 | In both outputs, all 168 H.264 and 173 AAC packets retained their presentation time, decode time and duration. Independent decoding produced identical video and PCM audio hashes. The audio still began 1.186 seconds after the first video frame. | Covers H.264/AAC stream copy in a 14-second clip. Multiple audio tracks, captions, rotation, timecode, HDR and incompatible codecs need explicit handling. |
| DOCX → ODT → DOCX and ODT → DOCX → ODT | Started with native files for both formats. At each editable step the package reopened, with the expected table cells and an image reference. Each final PDF contained two pages, the table text and image on page one, and the marker on page two. | Demonstrates simple editable content on this host. More complex layouts, fonts and scripts need separate fixtures and visual comparisons. |

Repeat the four-family study from the repository root after configuring the image/documents extras and local engines. The script runs only the project's fixture files, creates a temporary working directory, and exits on a failed check. [Study script](../../tests/bench_format_conversion.py)

```sh
uv run --no-sync python tests/bench_format_conversion.py
```

### Pillow and libvips on the same image

The Windows x64 libvips 8.19.0 web archive was 11,269,596 bytes, SHA-256 `daf0c7323d890263dddc20bbaa769bd42d01a7c499b146accb805ae2727f69f5`. Both engines read `tests/fixtures/assets/portrait.jpg`, applied its EXIF orientation and wrote PNG at compression level 6. Each ran in a new process per call, with one warm-up and five measured calls per configuration in alternating order. Times include process startup and file I/O. Decoding, hashing and file size checks ran outside the timer. [Exact Windows archive release](https://github.com/libvips/build-win64-mxe/releases/tag/v8.19.0) · [libvips PNG filter options](https://www.libvips.org/API/current/method.Image.pngsave.html)

| Encoder settings | Median time | Output bytes | Decoded result |
| --- | ---: | ---: | --- |
| Pillow, default PNG filter selection | 171.5 ms | 47,779 | Same oriented RGB |
| libvips, default PNG filter selection | 73.0 ms | 172,380 | Same oriented RGB |
| libvips, all adaptive PNG filters | 189.2 ms | 47,879 | Same oriented RGB |

To repeat the comparison, run the following three commands with new destination names per call. The expected SHA-256 of the reopened RGB pixel bytes is `170256ffb42e9a1adfe7b76c2b7d616cde2d23804dbf395dc686aa155e63a59f`. This generated 12-megapixel image compresses especially well. Peak memory, camera photos, tiled TIFFs and other operating systems were outside this comparison.

```sh
python -c "from PIL import Image, ImageOps; ImageOps.exif_transpose(Image.open('tests/fixtures/assets/portrait.jpg')).save('pillow.png', compress_level=6)"
vips autorot tests/fixtures/assets/portrait.jpg "vips.png[compression=6,keep=none]"
vips autorot tests/fixtures/assets/portrait.jpg "vips-adaptive.png[compression=6,filter=all,keep=none]"
```

Before expanding the advertised formats, rerun the suite on supported Windows, macOS and Linux builds, including at the project's input, pixel and output limits. Revisit libvips if it lowers peak memory or latency materially at comparable output size across representative large images. Revisit ImageMagick for a named missing reader or writer and Pandoc for a named semantic conversion. Each new direction needs an explicit fidelity contract and a reproducible test. [Proposed release gates](../superpowers/plans/2026-12-06-format-conversion.md#implementation-order-and-release-gates)
