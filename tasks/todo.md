# YouTube download pilot checks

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
