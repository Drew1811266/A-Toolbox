# Agent asset workflows

## Goal

An agent can inspect an unfamiliar file, read and cite PDF pages, subtitle a longer multilingual recording, and find a passage or frame inside a local folder. Keep processing local, use the existing worker and publication boundary, and expose the tools in the six-language Task library.

## Segments and acceptance

1. **Inspect a file.** Add `asset_inspect(path)` and export JSON with observed properties and candidate installed tasks. Use Pillow for images, ffprobe for audio and video, and pypdf for PDFs. An ordinary H.264/AAC movie and a movie with additional streams must produce different conversion guidance. Exercise a mislabeled file and an unavailable engine.
2. **Read a PDF with page citations.** Add `document_extract(path)` with an optional OCR mode. Export a numbered page record and text blocks that retain line and page associations. Qualify native text, a scanned page and a mixed document, including neighboring price rows. Report how each page was read and any unreadable pages. Compare heavier layout models in the technology evaluation.
3. **Generate longer multilingual subtitles.** Extend `media_generate_subtitles` in place. Retain English as the default and support explicit English, Simplified Chinese, Spanish, French, Japanese and Korean speech with a multilingual pack. Keep working audio bounded and subtitle times on the source timeline. Test a recording crossing chunk boundaries and measure recognition on language-specific fixtures. Evaluate Whisper and Qwen with their timestamp requirements.
4. **Search a local folder.** Add `asset_search(path, query)` with workspace-relative folder selection, bounded snapshots, SQLite text retrieval, and file plus page or timestamp results. Cover page text and timestamped SRT, nested folders and CJK text. Evaluate an optional local visual encoder against labeled frames with a real distractor before advertising visual matching.
5. **Verify the distribution.** Update operator guidance, optional dependencies, notices and localized tool cards together. Run regression tests, build the distributions, and call the installed server from an MCP client. Check the catalog from the installed CLI. Record tested combinations and limits in the release evaluation.

## Integration decisions

Single-file workers receive a read-only snapshot, and folder workers receive only the selected supported files under the configured input budget. Queries return original relative paths with one-based page numbers or millisecond time ranges. A missing optional engine must leave unrelated workflows available. Use the existing operator-managed store or an explicit local installation for model assets. Record candidate versions, adoption evidence, local checks and any outstanding qualification in the evaluations.
