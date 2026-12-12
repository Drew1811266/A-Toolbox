# Task library visual upgrade

11 December 2026 · A-Toolbox 0.9.0

The Task library uses one responsive, offline HTML file. The desktop view keeps the task list beside the selected task. On a phone the same task details open beneath their row. The first desktop visit shows all registered tasks and selects background removal when it is ready. A phone starts with the list closed. The example below was captured from an operator installation with 17 ready tasks. [Approved design](../../tasks/task-library-redesign/README.md) · [Desktop capture](../design/task-library-desktop.png) · [Phone capture](../design/task-library-phone.png)

| Design checkpoint | Observed result |
| --- | --- |
| Browse the actual installation | The image filter returned four tasks. A search for `catalog.pdf` returned asset inspection and cited PDF extraction. A plain `MP4` search included producers, and a filename ending in `.mp4` selected input-compatible tasks. An empty result cleared the selected detail. Clearing filters restored the full list and returned focus to search. |
| Understand a result | The embedded JPEG and PNG match the verified 640 × 512 files byte for byte. They render at equal size and expose the cutout's transparent background and handle. The PDF excerpt shows the two unchanged prices on page 2 with the actual line numbers. Setup guidance precedes the example on a partial OCR installation. A third-party task without a sample retained its formats, MCP identifier and parameter schema. |
| Use Settings and the keyboard | English is the default. Switching among English, Simplified Chinese, Spanish, French, Japanese and Korean retained the selected task, filename, input and availability filters. Escape returned focus to Settings. Tests also exercised blocked local storage, remembered language and untranslated third-party copy. |
| Read at different widths | Chromium checked 320, 390, 768, 896 and 1440 CSS pixels in all six languages. The filters wrap when their translated options need more room. At 390 × 844 the extracted prices, citations and MCP identifier were visible in the phone view. At 1440 × 1024 the desktop view showed both mug images and the first parameter. Native 200% browser zoom switched to the single-column layout. |
| Use the offline page | The CLI-generated page was opened with networking disabled. It made zero HTTP requests and reported zero console or page errors during the interactions. With JavaScript disabled the prepared examples and tool details opened through native disclosures. |

The existing Python renderer, native form controls, CSS and inline JavaScript handle the new layout. The wheel includes the project-owned examples and outline icons. Generating or viewing the examples requires only the base installation. Providers continue to supply formats, route restrictions, modes, site readiness and parameter schemas through their existing descriptors. [Fixture and license](../../tests/fixtures/matting/README.md) · [Browser acceptance check](../../tests/acceptance_catalog.py)

## Packaging and accessibility

Fresh wheel and source installations on Windows x64 and Debian 13 x86-64 generated their own local catalogs. The names shown as ready matched the MCP server in each installation. Each ran the offline, six-language browser checks and exported a PDF citation, searched local assets, inspected a file and generated subtitles. The project’s existing Codex MCP configuration passed the same end-to-end workflow with OCR, visual search and speech enabled.

The Windows regression suite passed 523 tests. Windows skipped four POSIX process-group tests and one test requiring symlink creation. Both Windows Python 3.11.16 and 3.13.15 passed the installed wheel and source browser and MCP checks. The installed HTML animation entry and the operator's YouTube and Bilibili entries also passed six-language discovery checks.

A separate base-only Windows wheel generated both examples in an empty workspace with Pillow, pypdf, ONNX Runtime and Playwright absent. Its 17 task states matched `toolbox_status`. An external browser exercised the generated file across the same five widths. Windows Edge 158 also passed the layout, language, keyboard and offline checks.

Windows Chrome 158 reported a CSS viewport change from 1418 to 709 pixels at 200% browser zoom. Debian Chromium reported 1440 to 720. On white, the heading measured 15.79:1, secondary text 7.20:1, the control border 3.72:1 and the keyboard focus outline 11.91:1. The focus outline and written status were visible with forced colors and reduced motion enabled. The embedded PNG's alpha values were 255 on the body, 0 through the handle and 0 on the background. The two displayed citation strings matched text read independently from the sample PDF.

## Repeating the checks

Generate the catalog with `a-toolbox tasks --no-open`. Pass the printed path to the visual check. The optional captures argument writes a desktop and a phone screenshot from that installation.

```sh
python tests/acceptance_catalog.py "<catalog-path>" --browser "<chromium-executable>" --captures "<output-directory>"
python -m pytest tests/test_catalog.py tests/test_catalog_browser.py
```

The installed workflow check compares the ready MCP names displayed by the browser with the real server's `tools/list` response before exercising the asset workflows. [CLI and MCP acceptance check](../../tests/acceptance_asset_workflows.py)
