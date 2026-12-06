# A-Toolbox product discovery

5 December 2026 · Research and product direction

A-Toolbox is an open-source collection of asset-processing plug-ins for AI agents. The first user has an agent on their own computer and wants it to **transform local files into deliverables**. An initial assignment could be “Resize the cover photo, cut a ten-second excerpt from the interview, take a still for the thumbnail, and turn the Word brief into a PDF.” The result the user cares about is a folder of files they can open and share.

Before asking for an export, the user needs to know what the toolbox can do with their files. The **Task library** opens in the user's browser. Someone with an interview recording can search for its filename to find frame extraction, cut detection and subtitles for an MP4. Each result shows accepted inputs, output and availability. Expanding it reveals the agent's tool name and parameters. The user can also browse by input type and narrow the list to tasks that need setup. The example page uses illustrative availability and can be regenerated with `uv run --no-sync python docs/design/preview.py`. [Open the example library](design/supported-tasks.html)

The secondary user is a contributor who knows a particular engine. They should be able to add an operation once and have it appear in each supported agent host. The product hypothesis is that a common setup, explicit tool parameters and reusable output paths save enough effort to justify maintaining a toolbox.

## What already exists

| Question | Evidence | Implication for A-Toolbox |
| --- | --- | --- |
| Does this product already exist? | ConvertAgent advertises local file conversion using FFmpeg, ImageMagick, LibreOffice and Pandoc. In the reviewed revision, its general conversion tool accepts an action and source, and its FFmpeg adapter receives input and output paths. [Upstream overview](https://github.com/vid-factory/convertagent/blob/faa0f0b875ee8f5845259d2d0d8f9034fc1528e7/README.md) · [Tool declaration](https://raw.githubusercontent.com/vid-factory/convertagent/faa0f0b875ee8f5845259d2d0d8f9034fc1528e7/src/mcp/server.ts) · [FFmpeg adapter](https://raw.githubusercontent.com/vid-factory/convertagent/faa0f0b875ee8f5845259d2d0d8f9034fc1528e7/src/engines/ffmpeg.ts) | Generic conversion is already available. Use parameter-sensitive jobs such as “cut seconds five through fifteen” and the ability to add a plug-in as the direct comparison. |
| How can a local agent call a tool? | The Model Context Protocol (MCP) defines named tools with input schemas and structured results. Its standard input/output transport lets the host launch a local server process. [MCP tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) · [MCP stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) | Expose a small set of discoverable operations. A tool response can identify a finished file on disk. A video can pass between operations without travelling through the model. |
| Would a skill suffice? | An Agent Skill packages instructions and can include scripts and reference materials. [Agent Skills specification](https://agentskills.io/specification) | A skill and a command-line tool make a credible baseline for agents with shell access. A skill can also teach a workflow once the underlying tools exist. |
| Which document engine fits an export? | LibreOffice Writer has DOCX and ODT filters and exports PDF. Font substitution can affect rendering. MarkItDown targets Markdown for language models. Pandoc documents how it preserves structure through conversion and where formatting can be lost. [Writer filters](https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html) · [Font substitution](https://help.libreoffice.org/latest/en-US/text/shared/optionen/01010700.html) · [MarkItDown](https://github.com/microsoft/markitdown) · [Pandoc manual](https://pandoc.org/MANUAL.html) | Use Writer for a shareable, paginated PDF. Validate layout with a known font set. Keep Markdown extraction as a distinct potential operation. |
| Which tools fit the proposed media operations? | Pillow supports resizing and EXIF orientation. ImageMagick also provides extensive image conversion. FFprobe exposes stream metadata as JSON. FFmpeg can seek, select streams and write derived media. [Pillow ImageOps](https://pillow.readthedocs.io/en/stable/reference/ImageOps.html) · [ImageMagick](https://imagemagick.org/) · [FFprobe](https://ffmpeg.org/ffprobe.html) · [FFmpeg](https://ffmpeg.org/ffmpeg.html) | Prefer Pillow for two common image formats in a Python runtime. Reuse one FFmpeg installation for both audio and video. Record actual dimensions, durations and timestamps. |
| How would community plug-ins be installed? | Python package entry points allow separately distributed packages to advertise plug-ins through package metadata. [Python Packaging User Guide](https://packaging.python.org/en/latest/guides/creating-and-discovering-plugins/) | Start with a small, versioned provider interface. Reuse entry points for independently installed providers when we have validated it with the built-in ones. |

## Architecture options

| Approach | Why choose it | Cost for this project |
| --- | --- | --- |
| **One local MCP server with optional plug-ins** | The user configures one workspace. Each enabled plug-in contributes individually named tools. The same file reference works across plug-ins. | We own a small runtime and must test that a failing or missing engine leaves the other tools usable. |
| Install each specialist as a separate MCP server | Each upstream project can own its integration, dependencies, release schedule and process. | The user configures each server. A workflow spanning several engines must reconcile file access, result formats and operating limits. |
| Distribute command-line tools with Agent Skills | Easy to reproduce a single operation in a terminal. A good fit when every target agent can run local commands. | The host must grant shell access and the agent must interpret each command's output. Consistent results across hosts become a convention we maintain. |

The selected architecture is one local MCP server. A useful test of its value is to pass a still extracted by the media plug-in straight to the image plug-in for resizing. The file contract and release criteria are in the [v0.1 architecture specification](superpowers/specs/2026-12-05-local-asset-exports-design.md).

Use the Codex environment already open on the A-Toolbox project for v0.1 acceptance testing. From a project chat, ask Codex to invoke the local MCP tools and verify the files they return. [Codex MCP configuration](https://developers.openai.com/codex/mcp)

## First comparison

Compare ConvertAgent, a skill invoking the native tools, and the proposed A-Toolbox interface from the same project Codex environment. Use the same input folder, prompts, target dimensions, time ranges, expected outputs and installed engines. Measure toolbox and engine setup time separately from processing time.

| Test | Evidence to collect |
| --- | --- |
| Resize an EXIF-rotated photo and a transparent PNG | Both outputs have the specified maximum edge, correct visible orientation and aspect ratio. Transparency survives in the PNG. |
| Cut seconds 5–15 from a recording | The exported WAV has the expected sample count and contains the marker at the expected offset. Duration alone cannot identify the right excerpt. |
| Take a frame from a video and resize it | The still contains the expected visual marker. The second tool accepts the first tool's returned path directly. |
| Export a DOCX and an ODT brief | Each PDF opens, contains the expected text and page count, and its table and embedded image match the approved layout fixture with the test fonts installed. |
| Find a supported task before giving Codex a file | A user can find the task for a DOCX, identify PDF as the output and tell whether the local document converter is available. |
| Add one extra operation and remove one optional engine | Record the core edits a contributor needs and which other operations stay available when an engine is absent. |

Record first-pass success, manual steps, elapsed setup time and any lost output or source changes. Reuse an existing implementation for every operation that passes. If an existing project also passes the plug-in extension check and all four export checks in the project's Codex environment with comparable setup, prefer extending or packaging it. A dedicated runtime needs a documented gap that would cost more to bridge upstream.

## Distribution decisions

Start with a small Python distribution and independently enabled providers if a dedicated runtime is warranted. The official MCP Python SDK and standard package entry points cover the protocol and discovery respectively. Check this choice again if the evaluation favors extending an existing implementation in another language. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [Python entry points](https://packaging.python.org/en/latest/specifications/entry-points/)

For the first release, detect locally installed FFmpeg and LibreOffice. Keep installation instructions and supported versions with the provider that needs them. FFmpeg's license terms depend on build options, so any later decision to redistribute binaries needs to identify the exact build and its notices. Apache-2.0 is a candidate for A-Toolbox's original code. The maintainers would choose the project license before publishing and record the licenses for dependencies and test fixtures separately. [FFmpeg licensing](https://ffmpeg.org/legal.html) · [LibreOffice licensing](https://www.libreoffice.org/licenses/) · [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)

This research is based on upstream documentation and source inspection. Installation effort, export fidelity and agent success rates need measurements on the proposed fixtures.
