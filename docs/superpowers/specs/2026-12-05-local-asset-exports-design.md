# A-Toolbox v0.1 · Local asset exports

5 December 2026 · Export architecture approved for planning · Task catalog added for review · [Implementation plan](../plans/2026-12-05-local-asset-exports.md)

## Product and scope

One user gives their local AI agent a folder and asks it to prepare files for delivery. A-Toolbox supplies one local Model Context Protocol (MCP) server with optional image, media and document plug-ins. The first release succeeds when the user can open the requested exports and the agent can use any export as the input to another compatible tool. Existing open-source implementations have first consideration for each operation. The comparison criteria are in the [product discovery brief](../../product-discovery.md).

For example, a user asks for a 640-pixel thumbnail from the 12-second mark of an interview video, a ten-second excerpt from the accompanying WAV recording, and a PDF version of the Word brief. The agent extracts a frame, passes its returned path to the image tool, trims the recording, and exports the document. It can give the user the finished files and their actual properties.

## First-release operations

| Agent tool | Supported inputs and result | Acceptance example |
| --- | --- | --- |
| `image_resize` | A still JPEG or PNG and a positive integer `max_edge_px`. Apply EXIF orientation, fit within the limit without enlarging the image, preserve aspect ratio, and write the source format. Preserve PNG transparency. | A portrait photo measures 4000 × 3000 before applying its 90° orientation tag. With a 1600 px limit the exported image displays upright at 1200 × 1600. |
| `audio_trim` | A mono or stereo PCM WAV or MP3 and integer `start_ms` and `end_ms`. The interval starts at or after zero, includes its start, excludes its end, has positive length and fits within the recording. Export a 16-bit PCM WAV at the decoded sample rate and channel count. | On a 48 kHz WAV fixture, the interval 5000–15000 ms yields 480,000 samples per channel. A known tone in the source occurs at the expected offset in the output. |
| `video_frame` | An H.264 MP4 and a nonnegative integer `time_ms` relative to the first displayed frame of the selected stream. Use the first H.264 video stream excluding cover art. Select the first frame at or after that time, write a PNG and return its actual timestamp. | A numbered video fixture yields the expected frame at 12 seconds. Its output path can immediately be used with `image_resize`. A request beyond the last frame returns `invalid_range`. |
| `document_to_pdf` | A DOCX or ODT file. Render a PDF with the locally installed LibreOffice Writer and fonts. Return the page count. | A two-page brief containing a table, an embedded image and a page break yields two readable pages. Test text, page count and rendered layout against the fixture with the specified fonts. |

Full-video transcodes, slide decks and spreadsheets are candidates for later releases. Each would need an output-specific acceptance test, such as slide pagination or spreadsheet print areas, before becoming an advertised tool.

## Supported tasks catalog

The proposed `a-toolbox tasks` command opens **Supported tasks** in the user's default browser. Run from the project workspace, it reads the same configuration and registry as the MCP server, checks enabled providers and generates a self-contained HTML file in the toolbox's local cache. It prints the file path and opens the page. The page works offline and shows when availability was checked. Running the command again refreshes that snapshot after a plug-in or engine changes.

The catalog is read-only. Each row has a task name, a short description, its input and output formats, and its availability. For example, **Extract a video frame** takes an H.264 MP4 and produces a PNG. Desktop users can scan four columns. On a narrow screen, the input, output and availability appear as labeled lines under each task. Availability is always written in text. [Open the design preview with example data](../../design/supported-tasks.html)

| Availability | Meaning for the user |
| --- | --- |
| Ready | The provider is enabled, its prerequisites are available, and Codex can call this export. |
| Needs setup | A provider package, engine or required capability is missing. Show the specific setup step. |
| Disabled | The provider is installed and turned off in this project's configuration. Show which provider to enable. |
| Unavailable | The provider failed its checks or registration. Show the reported reason. |

Show the four shipped exports and tasks declared by installed extensions. Read their descriptions independently of loading conversion engines. Only a ready export appears in the MCP list of callable export tools. The catalog omits administrative operations such as `toolbox_status`. If every export is unavailable, their rows and remedies stay visible.

## System boundaries

```mermaid
flowchart LR
    H["Local agent host"] <-->|"MCP over stdio"| R["A-Toolbox runtime"]
    K["Plug-in task registry"] -->|"Ready operations"| R
    K -->|"Task descriptions and availability"| C["Supported tasks catalog"]
    R --> I["Image plug-in · Pillow"]
    R --> M["Media plug-in · FFmpeg and ffprobe"]
    R --> D["Document plug-in · LibreOffice Writer"]
    I --> S["Per-call staging"]
    M --> S
    D --> S
    S --> V["Runtime verifies and publishes"]
    V --> E["Workspace exports folder"]
```

**Agent interface.** The host launches the server with the workspace configured by the user. Each ready operation appears as a named MCP tool with an input and output schema. A small `toolbox_status` tool reports enabled providers, detected engine versions and remedies for missing dependencies. A reduced installation still advertises its usable tools. Use standard MCP tool results with structured metadata and a short serialized text equivalent. [MCP tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) · [Local transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)

**Shared runtime.** The runtime resolves workspace-relative source paths, validates operation parameters, allocates staging space and dispatches to the selected provider. It owns output validation, publication, cancellation and error reporting. Run native parsers and converters in supervised child processes with per-operation time and output-size limits. Start with one active conversion per server. A second concurrent call can receive a retryable busy result.

**Providers.** Each provider declares an identifier, interface major version, unique tool names, required engines, supported formats, and schemas. Each export declaration also supplies a display name, a one-line description and labels for the input and output formats. The catalog, `toolbox_status` and MCP discovery reuse these declarations and the same readiness checks. The four built-in task descriptions ship with the core so people can see what optional providers offer before installing or enabling them. Installed extensions supply the same lightweight metadata with their packages. Only enabled providers are probed. A provider's worker receives the resolved source, validated arguments and a private staging directory and returns a candidate file and its metadata. The runtime reports incompatible registrations and duplicate tool names through status and withholds affected tools. Other providers remain available. Built-in and independently installed providers use the same contract.

**Packaging.** Python with the official MCP SDK is the proposed implementation if a dedicated runtime is needed. Pillow handles the image operation. The media and document providers supervise locally installed FFmpeg and LibreOffice respectively. Python package entry points support adding trusted, explicitly enabled providers without editing the dispatcher. An existing provider in another language can be reused through a local executable adapter. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [Python plug-in discovery](https://packaging.python.org/en/latest/guides/creating-and-discovering-plugins/)

## The file contract

1. **Select the source.** Every operation accepts a `path` relative to the configured workspace. The runtime checks the resolved path, including symlinks and Windows junctions, and accepts a regular file of a supported type. The operator chooses the root. Tool arguments cannot expand it.
2. **Produce a candidate.** A provider works on a read-only source and writes into a unique staging directory on the export filesystem. Native tools receive a fixed executable, a structured argument list, and a local input. LibreOffice uses a private profile so a conversion can run independently of the user's open office session. Providers are trusted local software and run with the user's OS permissions. Configure the first-party workers to avoid fetching external assets or running document macros. [LibreOffice start parameters](https://help.libreoffice.org/latest/en-US/text/shared/guide/start_parameters.html)
3. **Publish an export.** Verify that the candidate is a regular file inside staging, opens as the promised type and has the reported dimensions, duration or page count. Recheck the destination's containment and publish the finished file by renaming it into `exports/<job-id>/<filename>` inside the workspace. The unique job directory prevents two inputs with the same name or two successful repeats from colliding. On cancellation or failure before publication, discard staging. Completed exports belong to the user and remain available across server restarts.
4. **Hand it back to the agent.** Every success returns `output.path`, MIME type, byte size, source path, operation, engine version and measured properties. For example, `video_frame` could return `exports/j17/interview.png` with `actual_time_ms` of 12000. The next call supplies that same path as the source to `image_resize`. Large binaries stay on disk.

An illustrative structured result shows the handoff. The engine version and file properties below are example values.

```json
{
  "operation": "video_frame",
  "source": { "path": "inputs/interview.mp4" },
  "output": { "path": "exports/j17/interview.png", "mime_type": "image/png", "bytes": 84320 },
  "properties": { "width_px": 1280, "height_px": 720, "actual_time_ms": 12000 },
  "engine": { "name": "ffmpeg", "version": "7.1" }
}
```

A tool execution failure sets MCP's `isError` and supplies an application error with `code`, `message`, `retryable` and an optional `hint`. For example, `invalid_range` invites corrected parameters, `dependency_unavailable` calls for user setup, and `busy` permits retrying the same call. A timeout ends the worker and cleans its staged output. Diagnostics go to standard error so they cannot interfere with the protocol stream. Asset processing takes place on the user's computer. The host controls which tool results it shares with its model. [MCP tool errors](https://modelcontextprotocol.io/specification/2026-07-28/server/tools#error-handling)

## Delivery sequence and release criteria

| Milestone | Deliverable | Exit check |
| --- | --- | --- |
| 1. Verify reuse | Compare ConvertAgent and a skill using the native tools on the same four export jobs. Record each fit or gap and the smallest viable adaptation. | Select reuse, an upstream extension, or a thin adapter for each operation. Record setup effort and verify file properties independently. |
| 2. Ship one working path | In the A-Toolbox project's existing Codex environment, discover and invoke `image_resize` and open the file at the returned path. | Check orientation, alpha, an input path containing spaces, and unchanged source hashes. A failed write publishes zero partial files. |
| 3. Prove composition | Add audio trim and video frame through the media provider. | Check sample count, content markers and frame timestamp. Pass the frame to the image tool verbatim. With FFmpeg unavailable, resizing still works and status explains the missing engine. |
| 4. Prove document fidelity | Add DOCX and ODT export through the document provider. | Check text, pagination, table and image placement with fixed fonts. Exercise a conversion with Writer already open, two same-named inputs, and a forced timeout. |
| 5. Qualify the public release | Open the local browser catalog, invoke all four operations from the project's Codex environment, then enable a separately packaged example provider. | All four exports pass their fixture checks. The catalog's ready rows match the callable exports. The example appears in the catalog and in Codex with zero core or UI edits. Publish the test results, setup instructions, chosen license and third-party notices. |

Use the current Windows development project as the reference environment. Record the OS, Codex, engine and font versions with the fixture results. Future platform support can be documented when the same checks pass there.

For a first-use trial, give five users the mixed-asset folder. Ask each user to locate the DOCX-to-PDF task in the catalog and identify whether it is ready, then give them the same plain-language export request. The proposed target is at least four completing the exports without manual converter commands within ten minutes after prerequisites are installed. Measure prerequisite installation time separately and report end-to-end time as well. This is a product target for evaluation.
