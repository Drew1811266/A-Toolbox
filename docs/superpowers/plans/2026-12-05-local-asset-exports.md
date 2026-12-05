# Local asset exports implementation plan

5 December 2026 · Implemented and tested locally

The remaining checkboxes cover initial setup timing, fresh-chat discovery and participant evaluation. [Engine evaluation](../../evaluation/engine-fit.md) · [Verification record](../../evaluation/compatibility.md)

**Goal.** A user can open a local browser catalog, see which tasks are ready, and ask their local agent to resize an image, trim audio, extract a video frame or render an office document to PDF. Each call produces a file the user can open and the next compatible tool can consume.

**Architecture.** The agent connects to one local MCP server over stdio. Optional providers supply individually named operations. The runtime owns workspace access, staging, publication, error reporting and the file reference handed back to the agent. [Approved specification](../specs/2026-12-05-local-asset-exports-design.md)

**Technology.** Evaluate existing providers first. The reference design for new code uses Python, the official MCP SDK, Pillow, local FFmpeg and ffprobe executables, and LibreOffice Writer. The first engineering decision is which pieces to adopt, extend or write. [Research and comparison criteria](../../product-discovery.md)

## Execution order

| Task | Depends on | Result available for review |
| --- | --- | --- |
| 1. Establish the baseline | — | Reproducible files, expected outputs and a decision for each engine |
| 2. Define and protect file handoff | 1 | A verified export can be published, reopened and passed to another operation |
| 3. Deliver the image operation in the project's Codex environment | 2 | First complete user journey from a natural-language request to a resized photo |
| 4. Supervise local converters | 3 | Missing, slow or interrupted native tools leave the server usable |
| 5. Deliver audio trimming | 4 | A verified WAV containing the requested interval |
| 6. Deliver video frames and cross-plug-in use | 4 | A verified video frame passed directly to the image operation |
| 7. Deliver document export | 4 | A paginated PDF from DOCX or ODT |
| 8. Display supported tasks in the browser | 4 | A local catalog of task names, formats and availability generated from the project registry |
| 9. Qualify extensions and release | 5, 6, 7, 8 | A separately installed provider, four exports verified in the project's Codex environment, a verified task catalog and first-use measurements |

The proposed file names below apply to the Python reference design. When Task 1 selects an upstream implementation, map its existing files to the same responsibilities and keep the acceptance checks. Use Codex already open on this Windows development project as the agent test host. On the planning machine, FFmpeg and ffprobe were absent from the command path, and LibreOffice was absent from that path and its standard install directories. Provision these dependencies explicitly for the native-engine trials and record setup time.

## Task 1 · Establish the baseline

- [x] Prepare redistributable fixtures with an explicit license and independent expected results. Include an EXIF-rotated JPEG, a transparent PNG, a 48 kHz WAV with a timed tone, an MP3 of the same signal, a numbered H.264 MP4, and two-page DOCX and ODT briefs with an embedded image and a table. Record source hashes, the font set and the locations of the audio and video markers in `tests/fixtures/manifest.json`.
- [ ] From the project's Codex environment, give ConvertAgent and a skill calling the native tools the same input folder and four requests. Record each candidate's revision, installed engine versions, setup time, manual steps, whether it accepted the actual parameters, and the verified outputs in `docs/evaluation/engine-fit.md`. An unsupported operation is an evaluation result.
- [x] Select an implementation for each operation. Adopt a passing component. For a gap, compare the change needed upstream with a thin adapter and record the reason for the choice. Check whether an existing runtime can meet the workspace, stdio and extension requirements and supply the task names, formats and availability needed for the browser catalog.

**Exit check.** Every operation has an expected output and a documented reuse decision. A different operator can repeat the comparison using the recorded materials.

## Task 2 · Define and protect file handoff

- [x] Define the result and error fields in `src/a_toolbox/contracts.py` from the approved example. Success carries `operation`, `source.path`, `output.path`, `output.mime_type`, `output.bytes`, `properties` and `engine`. Errors carry `code`, `message`, `retryable` and an optional `hint`.
- [x] In `src/a_toolbox/workspace.py`, resolve a relative path against the operator's root. Allocate a private staging directory on the destination filesystem and, after validation, publish into a new `exports/<job-id>/` directory. Constrain both resolved input and output locations to that root. Preserve successful outputs across restarts. Recover abandoned staging belonging to an ended worker without touching active jobs or completed exports.
- [x] In `tests/test_workspace.py`, exercise a Unicode path with spaces, a link or junction outside the root, a redirected export directory, two inputs with the same filename, and a failed write. Compare original hashes before and after. Reopen the successful `output.path` using the ordinary input resolver.

**Verify.** Run `python -m pytest tests/test_workspace.py -q`. A published path is readable after restart, same-name exports are distinct, and failed or out-of-workspace requests publish zero files.

## Task 3 · Deliver the image operation in the project's Codex environment

- [x] Introduce the installable runtime in `pyproject.toml` and its stdio entry point in `src/a_toolbox/server.py`. Register `image_resize` from `src/a_toolbox/providers/image.py` and expose `toolbox_status`. Use the MCP SDK to list and call the tools and to return schema-valid structured results plus a serialized text equivalent.
- [x] Start with the JPEG and PNG fixtures. Honor EXIF orientation before sizing, preserve aspect ratio, keep PNG alpha, and avoid enlarging small inputs. Publish the verified result through Task 2. Exercise an unreadable image, a pixel-limit rejection and a nonpositive `max_edge_px` in `tests/test_image.py`.
- [ ] Connect the local A-Toolbox MCP server to the project's existing Codex environment with the fixture folder as its workspace. In a project chat, ask for a 1600 px version of the portrait. Record the `image_resize` invocation and its returned path, then open that file independently to verify the result.

**Verify.** Run `python -m pytest tests/test_image.py tests/test_workspace.py -q`. The portrait is upright at 1200 × 1600. A transparent 1200 × 600 PNG resized to a 640 px maximum becomes 640 × 320 with its transparent test pixel intact. The host returns a usable workspace-relative path.

## Task 4 · Supervise local converters

- [x] In `src/a_toolbox/registry.py`, read the shipped and installed provider descriptors, including each export's display name, description and format labels. Probe only explicitly enabled providers. Use this registry to list ready exports through MCP and report each task's availability, reason and setup hint through status. If an engine disappears during a call, return `dependency_unavailable`.
- [x] In `src/a_toolbox/worker.py`, supervise a worker process and any converter children. Route the image decoder through this worker as well. Supply fixed executables and typed arguments, keep diagnostics off protocol stdout, and apply time, input and output limits. Start with one active job per server. Return `busy` for a concurrent call. Connect client cancellation, timeout and host shutdown to worker termination and staging cleanup.
- [x] Add a controllable local test worker in `tests/test_worker.py`. Have it succeed, fail after a partial write, exceed its byte limit, and wait for cancellation. Use deliberately small limits to make these cases repeatable. Record the proposed shipping limits from measurements on the real fixtures before release.

**Verify.** Run `python -m pytest tests/test_worker.py -q`. After each failed or cancelled job, the next image request succeeds, the worker's descendants have exited, the source hash matches, and the failed job has no published output.

## Task 5 · Deliver audio trimming

- [x] Add `audio_trim(path, start_ms, end_ms)` to `src/a_toolbox/providers/media.py`. Probe the input, validate the half-open interval, decode the selected samples and export 16-bit PCM WAV at the input's decoded sample rate and channel count.
- [x] In `tests/test_audio.py`, request 5000–15000 ms from the 48 kHz reference WAV. Expect 480,000 samples per channel and the source's seven-second tone at sample 96,000 in the output. Verify the MP3 against an independently decoded reference for the same interval. Check reversed, empty and past-end intervals.

**Verify.** Run `python -m pytest tests/test_audio.py -q` with the media provider enabled. Check the output with an independent WAV reader. Invalid intervals return `invalid_range` and leave the export folder unchanged.

## Task 6 · Deliver video frames and cross-plug-in use

- [x] Add `video_frame(path, time_ms)` to the media provider. Select the first H.264 video stream excluding cover art. Work from its first displayed frame, select the first frame at or after the requested offset, and return the decoded presentation time in `properties.actual_time_ms`.
- [x] In `tests/test_video.py`, ask for 12000 ms from a numbered 25 fps fixture beginning at zero. Verify frame 300 using zero-based numbering. Include a variable-frame-rate fixture where the requested time falls between frames and a request after the final frame.
- [x] In `tests/test_handoff.py`, send the returned `output.path` verbatim to `image_resize` with `max_edge_px` of 640. Check the resized marker and dimensions. Confirm that the video and intermediate PNG retain their pre-resize hashes.

**Verify.** Run `python -m pytest tests/test_video.py tests/test_handoff.py -q`. The intermediate and final files open independently. The variable-rate result reports the selected frame's actual time. The out-of-range call has no output file.

## Task 7 · Deliver document export

- [x] Add `document_to_pdf(path)` to `src/a_toolbox/providers/documents.py`. Detect a working Writer installation and run each conversion with a private profile and staged output. Configure the worker to process local assets with macros disabled and external asset loading disabled.
- [x] Verify the candidate PDF with an independent reader before publication. In `tests/test_documents.py`, check the page count and expected text in the DOCX and ODT exports. Render each PDF with fixed fonts and a fixed reference viewer and compare the page break, table and image against approved reference pages.
- [x] Repeat with the user's Writer session open, a corrupt office file and a forced timeout. An ordinary document containing an external linked asset must finish with a documented local-only outcome or an actionable error. Capture outbound requests during that fixture and require zero.

**Verify.** Run `python -m pytest tests/test_documents.py -q`. Both valid briefs produce readable two-page PDFs. Confirm the existing Writer session remains usable, failed conversions publish zero files and each response reports the observed page count.

## Task 8 · Display supported tasks in the browser

- [x] Add the `a-toolbox tasks` entry point to `pyproject.toml` and the local page renderer to `src/a_toolbox/catalog.py`. Use the project configuration and the registry from Task 4. Generate fresh, self-contained HTML in the local application cache with the check time and print the path before opening it in the default browser. Render provider-supplied names, descriptions and hints as text. Opening the catalog must work with an empty asset folder and offline.
- [x] Render accessible rows for the shipped operations and installed extensions. Show the task, accepted files, output format and written availability. Pair each non-ready row with its reason or setup hint. Reuse the [browser design preview](../../design/supported-tasks.html) for layout. The production page gets its rows from the registry.
- [x] In `tests/test_catalog.py`, render the same registry under fully provisioned, missing-engine, disabled-provider and failed-registration configurations. Check that every known task appears once per provider, that remedies identify the affected dependency, and that the ready task IDs equal the MCP export tool IDs. Exclude administrative tools from the comparison. Reopen after changing the fixture configuration and confirm that the status updates without invoking a converter.

**Verify.** Run `python -m pytest tests/test_catalog.py -q`. From this project's Codex environment, launch the catalog and open the generated local file. Read all four tasks and their formats at desktop and narrow viewport widths. Confirm that the page loads offline and shows a setup hint when a required engine is missing.

## Task 9 · Qualify extensions and release

- [x] Publish the provider interface from `src/a_toolbox/contracts.py`. Exercise Python entry-point discovery for independently installed, explicitly enabled providers in `tests/test_registry.py`. A separately packaged sample must add one tool that appears in the reopened catalog and in MCP discovery with zero core or UI edits. A duplicate tool name or incompatible interface major must be visible in status while unrelated tools remain callable.
- [x] From this project's Codex environment, invoke `image_resize`, `audio_trim`, `video_frame` and `document_to_pdf` on their fixtures. Open and verify each export, then pass the returned video frame path directly to `image_resize`. Recheck discovery with the media provider unavailable. Record the four operation results, file handoff, execution times, failure recovery, and OS, Codex, MCP SDK, engine and font versions in `docs/evaluation/compatibility.md`.
- [ ] Run the five-user first-use trial from the specification. Ask each user to find the DOCX-to-PDF task in the catalog and identify its availability before requesting the exports. Measure setup separately and overall. The proposed release target is four users completing the mixed exports within ten minutes of having the prerequisites ready, without entering converter commands.
- [x] Before publishing, document installation, optional engines, workspace configuration, limits, supported versions and the extension example. Select the project license, inventory dependency and fixture licenses, and include the required notices for the files actually distributed.

**Verify.** Run the complete suite with `python -m pytest -q` in the fully provisioned toolbox environment. Separately exercise the minimal toolbox installation with the image plug-in enabled and the native engines absent. Record four valid exports from the project's Codex environment. In both configurations, check that the catalog's ready tasks match the callable export tools. Include the third-party example and first-use results in the release record. If users miss the trial target, use their observed failures to revise setup or tool descriptions and repeat the trial.

## Review focus

| Condition | Owning check |
| --- | --- |
| A retry follows a timeout or a failed publish | Tasks 2 and 4 check for intact sources, distinct successful outputs and clean staging |
| A junction redirects a valid-looking workspace path | Task 2 checks the resolved input and publication destination |
| An agent gets a plausible duration from the wrong part of the recording | Task 5 checks the tone offset as well as sample count |
| A requested video time falls between displayed frames | Task 6 checks frame content and the returned presentation time |
| Local fonts or an existing Writer session change the exported document | Task 7 checks rendered pages with known fonts and an open Writer session |
