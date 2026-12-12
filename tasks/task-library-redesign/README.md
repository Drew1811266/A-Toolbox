# Task library visual redesign

Approved on 11 December 2026. The implemented interface and its acceptance evidence are recorded in the [release evaluation](../../docs/evaluation/task-library-redesign.md).

A person opening A-Toolbox should be able to find a task for their file, see what it produces, and tell whether this installation can run it. The visual brief calls for a minimalist interface with white as the primary color. The installed 0.8.0 catalog used for planning listed 17 ready tasks. Other installations can have different plug-ins, setup states and totals.

## Approved combined design

Use the **split-view catalog** to find a task and the **visual guide** to show what that task produces. The selected task owns its example. The slim white header holds the A-Toolbox name and Settings. White `#FFFFFF` surfaces, charcoal `#202326` type and fine gray dividers carry across both views. Use a local sans serif for interface text, the existing CJK fallbacks for translated labels, and monospace for MCP identifiers. Pair each status color with a written label.

**Desktop.** Give the task list roughly a third of the width. Place search, input type and availability above it. Selecting a row opens its details alongside the list. Follow the task name and readiness with a short explanation, a labeled example, and the MCP tool name, plug-in and parameters. If setup is required, show the relevant instruction beside the status, above the example. The background-removal study keeps both images at the same scale and fits the tool name and first parameter below them in the same view. [Desktop mockup](combined-desktop.png)

**Phone.** Put the same search and filters above a single list. Tapping a row expands its example and details directly beneath its title. Closing it returns focus to that row and preserves the reader's position. Use two image tiles while their captions and contents fit comfortably, then stack them in input-to-output order. The phone study shows a PDF search, the two matching tasks, and a selected result with readable cited text. [Phone mockup](combined-mobile.png)

**Selection and language.** Filtering keeps the current task selected while it matches. If it drops out on desktop, display the first match and keep keyboard focus in the search field or filter the reader is using. On a phone, let the reader open the next row. With zero matches, clear the detail and offer one reset action. Changing language preserves the search, filters and selected task. Translate the interface labels and keep file contents, parameter names and MCP identifiers as authored.

## Examples used in the proposal

| Task | What the reader sees | Verified files |
| --- | --- | --- |
| Remove an image background | The same 640 × 512 blue mug appears on wood in the input and on a transparency grid in the output. The PNG has transparency in the background and through the handle. | [Source JPEG](../../tests/fixtures/matting/mug.jpg) · [Actual PNG export](examples/mug-cutout.png) · [Fixture and license](../../tests/fixtures/matting/README.md) |
| Read a PDF with page citations | The input shows two prices on page 2. The output displays `Yellow suitcase 72.50` as line 1 and `Green suitcase 65.00` as line 2. Those labels present a short excerpt from the exported JSON. | [Two-page sample PDF](examples/catalog.pdf) · [Actual JSON export](examples/catalog-pages.json) |

The desktop and phone mockups illustrate the layout. The linked PNG and JSON were generated through `image_remove_background` and `document_extract`. For implementation, embed compact examples prepared from verified project fixtures in the offline catalog. Opening a task displays its prepared example. Keep the full supported formats visible in task details so a JPEG example also leads readers to the supported PNG input. A plug-in without a sample goes directly from its input and output formats to its technical details. The renderer gets task names, counts, parameters, mode-specific setup and conversion restrictions from the installed registry.

## Earlier visual studies

| Study | Where it works best | Design trade-off |
| --- | --- | --- |
| [Editorial index](editorial-index.png) | Browsing the full catalog. Task names, formats and status share consistent columns. | Parameters take one disclosure to reach. |
| [Split-view catalog](split-view.png) | Reading detailed requirements while keeping search results in view. The pictured `catalog.pdf` search matches two real tools. | The two panes need desktop width. On a phone, opening a result should reveal its details inline and preserve the search. |
| [Visual guide](visual-guide.png) | Understanding an unfamiliar image task. The blue mug makes the change from a photograph to a transparent cutout visible at a glance. | Paired examples take space in the browsing view. The combined proposal gives that space to the selected task. |

## Development tasks and acceptance checks

| Phase | Deliverable | Acceptance check |
| --- | --- | --- |
| 1. Review the combined design | Review the two static views. After approval, prototype selection, inline expansion and a task that needs setup using the two verified examples. | At 1440 px and 390 px a reader can find the input filter, identify the output and reach the MCP identifier. Moving between results retains the query. A missing example leaves the task details readable. |
| 2. Rebuild browsing | Connect the split view and phone disclosures to the existing single-file catalog. Render installed plug-ins, search results and filter choices from the registry. | `MP4` finds matching inputs and outputs. `interview.mp4` finds input-compatible tasks such as subtitle generation. `catalog.pdf` finds PDF extraction and asset inspection in the built-in installation. A zero-result search clears the previous task's preview. Reset restores the full list. |
| 3. Build task details and Settings | Add the prepared samples and present MCP identifiers, parameters, per-direction conversion limits and per-site or per-mode readiness. Carry the visual design through Settings. | On a mixed setup, a reader can distinguish native PDF reading from OCR that needs installation. Switching among all six display languages retains the search, filters and open task. Check English on first use, blocked preference storage and third-party tasks without an example. |
| 4. Qualify the installed interface | Check the selected layout at 320, 390, 768 and 1440 CSS pixels, at 200% zoom, and using only a keyboard. Regenerate the example library and exercise fresh wheel and source installs. | Long French and CJK labels fit, focus is visible, status is readable without color, and opening and closing Settings returns focus predictably. Target at least 4.5:1 contrast for ordinary text and 3:1 for meaningful control outlines and focus. The CLI-generated page works with networking disabled, native task disclosures remain readable with JavaScript disabled, and the displayed tool names match the MCP server. Record browser captures and pass results in the release evaluation. |

Begin the implementation with the existing [catalog renderer](../../src/a_toolbox/catalog.py), [template](../../src/a_toolbox/assets/catalog.html), [stylesheet](../../src/a_toolbox/assets/catalog.css) and [interactions](../../src/a_toolbox/assets/catalog.js). The [browser regression suite](../../tests/test_catalog_browser.py) and [installed CLI and MCP acceptance check](../../tests/acceptance_asset_workflows.py) already cover much of the discovery and localization behavior.
