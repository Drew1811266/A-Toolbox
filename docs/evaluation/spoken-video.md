# Hard cuts and English subtitles

Decision recorded 5 December 2026 for the 0.2.0 development build. Use FFmpeg 9.1 for abrupt cuts and whisper.cpp 1.9.6 with Whisper Base Q5_1 for short English subtitles. Both tools run in the existing local media worker. The agent supplies a workspace path. Only the operator can select an executable or install weights.

## Repeated speech in 0.4.0

The narration handoff exposed a decoder error on repeated speech. The subtitle worker now passes `--max-context 0` so it decodes each audio window without carrying text from the previous window. With Base Q5_1, a 51.675-second script containing the same 83-word paragraph twice followed by a five-word ending went from 101 word edits out of 171 to zero. The final cue moved from 25.56 s to 49.72 s, in agreement with an independent small.en recognizer. Tiny Q5_1 went from three edits to two. Disabling temperature fallback alone left the original Base error in place. Greedy decoding retained one word error. [Narration regression](../../tests/test_narration.py) · [Upstream CLI option](https://github.com/ggml-org/whisper.cpp/blob/v1.9.6/examples/cli/cli.cpp)

The same decoder comparison on the three original speech recordings gave 3/88 edits for Base and 4/88 for Tiny with either setting. Joining the recordings with half-second pauses tested a speaker change across a window boundary and gave 3/88 for each model with either setting. The 0.2.0 measurements below used the original decoder default. Pass `--whisper-context -1` to reproduce them. [Benchmark harness](../../tests/bench_spoken.py)

## Hard-cut detection

Three H.264 clips contain four labeled cuts, one single-frame flash, moving shapes and a variable-frame-rate timeline with a nonzero origin. All four true positives below landed on the exact incoming frame. The independent frame export recovered the expected picture at 667.333333 ms and 1501.5 ms on the variable-rate clip. [Fixtures and labels](../../tests/fixtures/spoken/README.md)

| Detector | Found / labeled | False cuts | First / repeat, three clips | Peak memory | Additional disk |
| --- | ---: | ---: | ---: | ---: | ---: |
| FFmpeg 9.1 with flash suppression | 4 / 4 | 0 | 0.49 / 0.47 s | 59.2 MiB | 0 MB |
| PySceneDetect 0.7.3 ContentDetector | 4 / 4 | 1 | 0.80 / 0.79 s | 71.1 MiB | 176.2 MB |
| TransNet V2, ONNX Runtime 1.32.0 CPU | 4 / 4 | 0 | 2.00 / 1.97 s | 357.5 MiB | 126.2 MB |

FFmpeg analyzes a 96 × 54 RGB proxy at the source frame cadence. Its `scdet` threshold is 10. A one-frame lookahead checks for a brightness spike followed by a return to the previous color. The JSON records the incoming zero-based frame index and exact integer presentation tick in the declared time base. The milliseconds field truncates at nanosecond precision so an agent can pass it directly to `video_frame`. PySceneDetect used the default content threshold of 27 with a two-frame minimum. TransNet used the single-frame head, a 0.5 threshold, and the upstream padded 100-frame window advanced by 50 frames. [FFmpeg filter](https://ffmpeg.org/ffmpeg-filters.html#scdet) · [PySceneDetect release](https://github.com/Breakthrough/PySceneDetect/releases/tag/v0.7.3) · [TransNet V2 implementation](https://github.com/soCzech/TransNetV2)

The optional neural detector has independent evidence on more varied footage. NVIDIA's ShotBench reports BBC-dataset F1 of 0.967 for TransNet V2 and 0.889 for its PySceneDetect configuration. The local result supports the smaller FFmpeg implementation for the hard cuts tested here. Reopen the decision for dissolves, visually similar shots or sustained camera motion on labeled, real-world footage. The benchmark ONNX conversion was `edgetools/transnetv2` revision `4b2cef0e4f246904228785e9f0a693a2363e0a6b`, SHA-256 `c4d54a682bace32f25136ef83ca2c9d403e8f8193775efeb995172a0d95a8e0c`. [ShotBench comparison](https://github.com/NVlabs/ShotBench#run-evaluation) · [Conversion and license](https://huggingface.co/edgetools/transnetv2)

## Speech recognition

Each recognizer received the same three mono 16 kHz WAVs, totaling about 34.3 seconds and 88 reference words. One contains archival speech and two contain read English. The scorer lowercases text and compares words after removing punctuation. It counts spelling differences such as US and UK spellings. [JFK source recording](https://github.com/ggml-org/whisper.cpp/blob/v1.9.6/samples/jfk.wav) · [Read-speech audio and transcripts](https://huggingface.co/csukuangfj/sherpa-onnx-en-wenet-librispeech/tree/1e15713049e0cdef7609db97861d87aab5dee117/test_wavs)

| CPU recognizer | Word errors on the three clips | Aggregate WER | First / repeat, three clips | Peak memory | Additional disk |
| --- | --- | ---: | ---: | ---: | ---: |
| Whisper Base Q5_1 | 0, 0, 3 | 3.4% | 2.27 / 2.24 s | 237.5 MiB | 83.7 MB |
| Whisper Tiny Q5_1 | 0, 0, 4 | 4.5% | 1.44 / 1.39 s | 171.1 MiB | 56.1 MB |
| Moonshine Streaming Tiny, English | 1, 0, 4 | 5.7% | 1.60 / 1.60 s | 241.6 MiB | 129.7 MB |

Base earned the default on transcript quality. Tiny is an operator-selectable alternative for smaller installations. OBS LocalVocal also integrates whisper.cpp and lists the exact Base Q5_1 model. The current Moonshine Streaming architecture has a Hugging Face Transformers integration. The local trial used `moonshine-voice==0.1.6` and its native English `quantized_26_11_02` bundle. On the longer reading, Moonshine's two raw cues overlapped by 480 ms. The shipped exporter writes ordered, nonoverlapping SRT cues and reports its weight revision and digest. Timing validation covers cue ordering, playback origin and audio duration. Word-level and human-rated cue alignment remain open. Reevaluate on accented, noisy and multi-speaker speech before widening the supported languages or choosing another default. [LocalVocal model list](https://github.com/royshil/obs-localvocal/blob/master/data/models/models_directory.json) · [Moonshine model card](https://huggingface.co/moonshine-ai/moonshine-streaming-tiny) · [Transformers integration](https://huggingface.co/docs/transformers/v5.24.1/model_doc/moonshine_streaming)

## Repeat the measurements

The reference host ran Windows x64 on an AMD Ryzen 9 9950X with 96 GiB RAM and Python 3.13.15. Each timed call started a fresh child process. The first and repeat columns sum the individual wall times within each pass, with the OS file cache enabled. Peak memory is the largest sampled process-tree working set. Shared pages can be counted in more than one process. Whisper used four CPU threads and no GPU. TransNet used four intra-op threads. PySceneDetect used its OpenCV backend and Moonshine used its native runtime defaults.

Disk figures are decimal MB beyond the existing Python and FFmpeg installation. The additional FFmpeg cost is zero because frame and audio export already use its 221 MB executable pair. Python alternatives include their installed dependency trees. Whisper includes the complete 23.94 MB unpacked upstream CLI bundle and one model. Moonshine includes its 45.40 MB model and 1.67 MB spelling companion. The FFmpeg build reported `9.1-essentials_build-www.gyan.dev`. The upstream whisper.cpp Windows archive `whisper-bin-x64.zip` at build `b5907` has SHA-256 `ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b` and identifies itself as 1.9.6. The model installer pins both Whisper artifacts to a revision and SHA-256. [FFmpeg stable releases](https://ffmpeg.org/download.html) · [whisper.cpp release](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.6) · [Windows archive](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907) · [Model pins](../../src/a_toolbox/models.py)

For the optional comparison, install `scenedetect-headless==0.7.3`, `opencv-python-headless==5.1.0.95`, `onnxruntime==1.32.0`, `numpy==2.5.5`, `moonshine-voice==0.1.6` and `psutil==7.2.2` in a separate environment. Put `jfk.wav`, `0.wav`, `1.wav`, `trans.txt`, the two Whisper weight files, and the named ONNX conversion as `transnet-eval.onnx` in an assets directory. Point `--moonshine` at the unpacked native English model directory. Both passes emit one JSON record per measurement. [Benchmark harness](../../tests/bench_spoken.py) · [Moonshine downloads](https://github.com/moonshine-ai/moonshine)

```sh
python tests/bench_spoken.py --assets <assets> --ffmpeg <ffmpeg> --ffprobe <ffprobe> --whisper <whisper-cli> --moonshine <model-directory>
```

The project MCP acceptance run also covered normal worker startup, decoding, validation and atomic publication. The 14-second briefing produced its two cuts in 0.22 seconds and its three subtitle cues in 0.84 seconds. The first cue began at 1.186 seconds, the encoded audio track's start, and the last ended at 11.646 seconds. This run used installed weights, `UV_OFFLINE=1` and unreachable HTTP/HTTPS proxy endpoints. The installer separately passed a live pinned download and an offline file import. [Acceptance script](../../tests/acceptance.py) · [Timing, silence and handoff tests](../../tests/test_spoken.py)
