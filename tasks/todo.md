# HTML animation export checks

- [x] The HTML and its declared assets share one snapshot byte budget. Invalid paths, missing files and cancellation leave the workspace usable.
- [x] The isolated browser renders CSS, Web Animations and Canvas at the requested timestamps and the provider verifies the MP4.
- [x] The six-language library exposes both HTML filename extensions, MP4 output, parameters and setup instructions in a real browser.
- [x] Both the wheel and source archive rendered the example and returned a frame through installed CLI and stdio MCP checks on Windows and Debian. [Release evaluation](../docs/evaluation/html-animation.md)

### Final 0.6.0 distributions

The final wheel and source archive were installed separately on Windows and Debian. The three-second example rendered in 4.21 and 4.22 seconds on Windows, and 4.12 and 3.96 seconds on Debian, for wheel and source respectively. All four produced 90 H.264 frames and an independently checked midpoint PNG. The complete wheel contents matched the source package directory.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `a_toolbox-0.6.0-py3-none-any.whl` | 164,326 | `655acb5147baf795b448619e3033bb775dc7ac064cb553249462fe1c28773e01` |
| `a_toolbox-0.6.0.tar.gz` | 824,361 | `65e87332450af887320d3320e28e5d89befa47e2524d421d826d0bd2560402a3` |

## Previous YouTube download pilot checks

- [x] URL-only MCP input, canonical provenance, safe publication and existing file contracts pass focused tests.
- [x] Controlled media tests pass for a complete transfer, incomplete or oversized bodies, unsuitable formats and unavailable sources. Network and staging limits apply across the job.
- [x] All six catalog languages expose the tool, its input and its setup state. An installation without the extra can still use local tools.
- [x] The full regression suite and installed wheel and source checks pass. Record live YouTube download, frame extraction, image resizing and platform-specific results in the evaluation.

## Release verification on 7 December 2026

The final Windows run passed all 373 tests on Python 3.13.15. The download, transport and runtime suites passed all 131 tests on Python 3.11.16. The Debian 13 installed wheel passed 344 tests and skipped 29 cases for optional matting, narration and speech-recognition prerequisites. The installed Debian source passed all 143 focused checks. Both distributions reopened the public trailer through MCP, and their CLI-generated libraries passed the six-language browser checks. [Release evaluation](../docs/evaluation/video-download-release.md)

The source distribution was rebuilt to include the measured package results. Its only changed member was the release evaluation. The wheel was byte-identical. Clean Windows and Linux installations of this final archive repeated the live trailer → frame → thumbnail check in 61.86 s and 46.03 s respectively. Both produced the recorded MP4 hash and PNG dimensions.

| Final distribution | Bytes | SHA-256 |
| --- | ---: | --- |
| `a_toolbox-0.5.0-py3-none-any.whl` | 146,654 | `797e5fccee6245f3a559e8e7489f45f5657699bb02b63fe24baa21ed558494c5` |
| `a_toolbox-0.5.0.tar.gz` | 782,513 | `a2b7de6e06baf643e600c874a99eb7880cf5921020f3d74c0966db6156b9749c` |
