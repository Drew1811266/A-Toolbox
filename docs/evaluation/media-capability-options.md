# Local media capabilities for A-Toolbox

Research note, 5 December 2026. The product opportunity is to let an agent request an editable media result by name, on a user's local files. The four candidates below can each return one verified file through the existing MCP interface. The candidate models have published artifacts. Their speed, accuracy and installed footprint on this project's Windows machine still need measurement.

## What the agent would receive

| Proposed tool | First supported job | Result the agent can reuse |
| --- | --- | --- |
| `video_detect_cuts(path)` | Find abrupt shot changes in an H.264 MP4. | A JSON file containing ordered cut times relative to the first displayed video frame. The response includes a count and a few timestamps an agent can pass to `video_frame`. An uninterrupted shot yields an empty cut list. |
| `media_generate_subtitles(path, language?)` | Transcribe a short WAV, MP3 or the audio track of an MP4. | One UTF-8 SRT file with ordered, bounded cues. Video cues follow the source playback timeline, including an initial audio delay. No speech yields an explicit `no_speech` result. |
| `image_remove_background(path)` | Preserve a supported foreground subject in a still JPEG or PNG. | A PNG at the displayed dimensions with a continuous alpha channel. The supported subject class, such as people or products, belongs in the catalog description. |
| `text_to_speech(path, voice)` | Read a UTF-8 text file aloud using an installed voice. | One PCM WAV file with measured duration, sample rate, voice and language. A text file works with the existing workspace contract. |

A subtitle track and a cut list can be useful on the same video even when someone speaks across a cut. Keep those calls independent. An agent can then request, for example, “Caption this interview and show me the first frame after each edit.” The current `video_frame` and `image_resize` tools already supply the still images.

## Candidates and evidence

Sizes below are decimal MB of individual downloadable weight files. Each install also needs its runtime and any listed companion files.

| Capability | Component to evaluate | Selection evidence |
| --- | --- | --- |
| Hard cuts | FFmpeg `scdet` | The project's installed FFmpeg 9.1 reports this filter. It emits a frame timestamp when its scene-change score crosses the threshold and adds no model download. Compare full-rate, reduced-resolution decoding against the original resolution. Test flashes, camera pans and short shots. PySceneDetect's adaptive detector is a fallback if false positives persist. [FFmpeg filter](https://ffmpeg.org/ffmpeg-filters.html#scdet) · [PySceneDetect detectors](https://www.scenedetect.com/docs/latest/api/detectors.html) |
| Subtitles | `whisper.cpp` with multilingual Whisper tiny Q5_1 or base Q5_1 | Tiny is **32.2 MB**, base **59.7 MB**. The converted weights are tagged MIT. The runtime supports CPU inference and SRT output. Put both through the same recordings before picking a default. Compare transcription by language and cue timing as separate outcomes. [Tiny weights](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-tiny-q5_1.bin) · [Base weights](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base-q5_1.bin) · [Runtime and CLI](https://github.com/ggml-org/whisper.cpp/tree/master/examples/cli) |
| Portrait matting | MODNet with ONNX Runtime on CPU | Quantized weights are **6.6 MB** and full-precision weights are **25.9 MB**. Upstream explicitly licenses its models under Apache-2.0. Compare both on hair, motion-blurred edges and semi-transparent regions. Check that the exact graph runs with the chosen Windows CPU runtime. [Upstream scope and license](https://github.com/ZHKKKe/MODNet#license) · [ONNX weights](https://huggingface.co/Xenova/modnet/tree/fa2fa546052fba4c08921230a26cc69a333fca12/onnx) |
| Product or object cutouts | U²-Net's small `u2netp` saliency model | A community ONNX export is **4.6 MB**. It estimates foreground saliency. Test products separately, including thin features, holes, shadows and glass. A saliency mask alone gives insufficient evidence about semi-transparent edges. Verify the conversion's provenance and terms before selecting weights for a distributed pack. [Original model](https://github.com/xuebinqin/U-2-Net) · [ONNX candidate](https://huggingface.co/nfa04/u2netp-onnx/blob/8e72726f035efc3d1918c96b020d536f2b69ba0c/u2netp.onnx) |
| Narration | Kokoro-82M v1.0 ONNX with a preset voice | The quantized graph is **92.4 MB**. One example English voice file is **0.52 MB**. The weights are tagged Apache-2.0. Package and test a compatible text-to-phoneme frontend, tokenizer, voice and runtime together. Qualify each advertised language and voice on representative text. [Upstream model](https://huggingface.co/hexgrad/Kokoro-82M) · [ONNX graph](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/blob/1939ad2a8e416c0acfeecc08a694d14ef25f2231/onnx/model_quantized.onnx) · [Voice file](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/blob/1939ad2a8e416c0acfeecc08a694d14ef25f2231/voices/af_heart.bin) |

## How local model support could fit

**Recommended packaging.** Ship first-party task descriptions that the catalog can display immediately. Let the operator install selected model packs during setup, or import the same pack on an offline machine. A pack would identify its source repository, immutable revision, required files, byte sizes, SHA-256 digests, compatible runtime, language or voice coverage and applicable notices. Verify and publish the pack as a unit into a per-user cache. A tool call would resolve an installed pack by a stable ID and run locally. Reuse the registry's existing Ready and Needs setup states to expose the result. A missing voice or missing weight file should name the remedy.

Bundling all weights with the installer would simplify a first run on a disconnected machine and make every install pay for every feature. Operator-managed model paths would be quick for a developer prototype and leave each user to assemble compatible files. Selected packs make the setup reproducible and keep the model choice independent of the agent-facing tool name.

**Execution.** The current runtime snapshots one workspace input, runs a fresh worker, and publishes one nonempty output. Fixed outputs such as JSON, SRT, PNG and WAV fit that contract. Temporary decoded audio can live in private staging for the duration of the job. Model data belongs in a separate cache. The worker could report the chosen model and revision alongside measured output properties. Preserve existing input scope, cancellation, deadlines and atomic publication. [Runtime](../../src/a_toolbox/runtime.py) · [Worker contract](../../src/a_toolbox/contracts.py) · [Publication rules](../../src/a_toolbox/workspace.py)

**Latency and job size.** The current defaults are 90 seconds per job and 256 MiB per input. Begin with clips that fit both. Clock model loading, first result, total wall time, peak working memory and installed disk footprint on a reference Windows CPU. Repeat each call to expose the cost of starting another worker, then repeat with network access disabled. An installed model still has a load cost per process. Larger recordings or a persistent inference process would merit a separate decision based on those measurements. [Runtime limits](../../src/a_toolbox/config.py)

## Evidence for choosing a first release

| Test material | What to measure |
| --- | --- |
| Annotated hard cuts in constant- and variable-frame-rate clips, including a flash and an uninterrupted pan | Precision and recall within one displayed frame, processing time per minute and whether the reported timestamp selects the intended frame using the existing tool. Preserve original frame timestamps at reduced analysis resolution. |
| Permissioned speech with manual transcripts and cue times, plus silence and a video with a delayed audio track | Word error rate or character error rate as appropriate to the language, cue timing error, silence behavior and wall time divided by audio duration. A ratio under 1 means faster than real time. |
| Portraits and product images with reference alpha mattes | Edge error against the reference and visual review composited over light and dark backgrounds. Report results by subject class. Compare quantized and full-precision portrait outputs. |
| Narration samples with names, numbers, punctuation and long sentences | Listener intelligibility, pronunciation, missing or repeated words, clipping and generation time per minute of produced speech. Independently open the WAV and verify its reported properties. |

A low-dependency starting point is cut detection, followed by a comparison of the two subtitle models on the same video workflow. Matting can be evaluated independently as soon as the target subjects are known. Narration can follow once the first language and voice are selected. Further candidates that reuse these outputs include a shot contact sheet, transcript search returning playback times, and a silence report for editors. The first milestone is a product choice. These are proposed tasks for evaluation.
