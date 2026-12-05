# Local compatibility record

On 5 December 2026 the development checkout produced six files using the command declared in its project MCP configuration. A client in the existing Codex project initialized a real stdio session, listed tools, requested each export and reopened the result. The same client passed the frame path verbatim to the image tool. The active chat had started before server registration and did not expose the new tool namespace. Fresh-chat, natural-language discovery and the five-person trial are outstanding. [Reproducible acceptance run](../../tests/acceptance.py) · [Project MCP configuration](../../.codex/config.toml)

| MCP call | Verified output | Elapsed |
| --- | --- | --- |
| Resize the portrait to 1600 px | 1200 × 1600 JPEG after orientation, 32,881 bytes | 0.25 s |
| Trim the WAV from 5000 to 15000 ms | 480,000 mono samples at 48 kHz, 16-bit PCM. The seven-second marker starts at output sample 96,000. | 0.21 s |
| Extract the frame at 12000 ms | 800 × 450 PNG of zero-based frame 300, reported at 12000 ms | 0.24 s |
| Resize that returned PNG to 640 px | 640 × 360 with marker 300 intact. The original MP4 and intermediate PNG retained their hashes. | 0.15 s |
| Export the DOCX | Two-page PDF, 27,329 bytes, table and embedded image on the first page | 18.19 s |
| Export the ODT | Two-page PDF, 27,281 bytes, expected second-page marker | 13.16 s |

Times cover individual MCP calls with a running server. Ordinary variations in PDF metadata, library versions or fonts can change byte counts. The fixture checks use content and geometry. The acceptance script rechecks all source hashes and prints the actual paths and engine versions on every run.

## Test environment

| Component | Observed version or setting |
| --- | --- |
| OS and development host | Windows 11 x64 build 26300, Codex desktop 26.1201.5006.0 |
| Python, MCP and image processing | CPython 3.13.15, MCP Python SDK 1.30.0, Pillow 13.0.0 |
| Media processing | FFmpeg and ffprobe 9.1 Gyan essentials |
| Document processing | LibreOffice Writer 26.8.3.1, pypdf 7.2.0, Poppler pdftoppm 26.11.0 |
| Fonts | Fixtures request Liberation Sans. On this Windows image both PDFs embedded ArialMT (system Arial 7.07). The reference pages use this observed substitution. |
| Browser | Chrome 158.0.8127.38, separate headless profile, file URL, offline at 1280 px and 360 px |

Both viewport widths exposed four accessible column headers and four task row headers. Document width matched viewport width. The page made zero HTTP requests during navigation and produced zero runtime errors. The catalog is a snapshot. Rerunning the tasks command refreshes it.

## Reliability and installation checks

- The mixed-format suite covers EXIF rotation, alpha, no enlargement, decoded MP3 sample equality, variable-rate video, invalid ranges, corrupt documents, layout against the reference PNGs, and conversion while another private Writer session remains open. A loopback HTTP listener saw zero requests for a rejected document with a linked image.
- Timeout, cancellation, concurrent calls, oversized and partial output, redirected workspace directories and restart recovery have automated checks. Staging is cleaned and a subsequent call succeeds. The runtime defaults are 90 seconds per worker, 256 MiB input, 128 MiB output and 40 million pixels. The largest measured fixture conversion was the DOCX at 18.19 seconds in this acceptance run. Production workload limits remain to be characterized.
- With the media and Writer paths unavailable, only image resizing and status were advertised. Installing and enabling the independent text example exposed `text_count` in both the catalog and MCP. The extension's exported counts were opened and checked. Malformed or conflicting descriptors produced a visible diagnostic and left unrelated tasks usable. [Provider example](../../examples/text-stats)
- The repository fixture run and package checks were performed locally. macOS and Linux, a real first-time installation on another person's machine, and a public distribution remain unqualified.

The first-use trial calls for five people to find the DOCX-to-PDF task, identify its availability and request the mixed exports in plain language. Record prerequisite installation time separately. The proposed target is four of five users completing the tasks within ten minutes after setup. No participant results have been collected. [Approved release criteria](../superpowers/specs/2026-12-05-local-asset-exports-design.md)
