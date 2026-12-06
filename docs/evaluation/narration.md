# English narration on a local CPU

Decision on 6 December 2026. Use the quantized Kokoro v1 graph with the US English presets Heart (default) and Michael. An agent gives `text_to_speech` one workspace-relative UTF-8 text file of up to 2,000 characters. It receives a mono 24 kHz, signed 16-bit PCM WAV and its measured properties. The graph, tokenizer and both voice files form one optional 93,409,577-byte pack. [Upstream model](https://huggingface.co/hexgrad/Kokoro-82M) · [Publisher’s voice inventory](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) · [Exact conversion](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/tree/1939ad2a8e416c0acfeecc08a694d14ef25f2231)

## Why this model

KittenTTS 2 Nano INT4 gave the best transcription result and fastest sustained synthesis in this trial. Its English frontend loaded spaCy, PyTorch, Transformers and a learned pronunciation model to run the 8.8 MB graph. The exercised environment and weights together occupied about 993 MB. Kokoro and both voices occupied about 209 MB including their Python runtime dependencies, started faster in a new worker, and yielded one transcription difference over 169 words with either voice. A-Toolbox starts a fresh worker per export, so time to first speech on a short script carries more weight here than throughput on a long recording. This is a choice for short, local agent jobs on the tested CPU. [KittenTTS 2 Nano files](https://huggingface.co/KittenML/kitten-tts-2-nano/tree/0843ae614780b04e4260c91b601e374c4b81250d) · [Kitten English frontend](https://github.com/KittenML/KittenTTS/blob/c9b069436628a030165135e2d2570c210e3c74aa/kittenml/kittentts2_tiny/frontend/english.py)

An independent Raspberry Pi 5 comparison reports English word error rates of 3.3% for Kokoro v1, 3.3% for KittenTTS Nano 0.8 and 7.4% for Pocket 18.2M under its dual-recognizer method. Its inputs, hardware and frontend differ from ours. FluidAudio publishes a separate Kokoro integration and benchmark. Sherpa-ONNX documents Kitten and Pocket integrations. The newer KittenTTS 2 Nano quantization has less independent evidence for its exact English presets. [Pi comparison and methodology](https://ai-tier.com/tts) · [FluidAudio benchmark](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/TTS/Benchmarks.md) · [Sherpa Pocket integration](https://k2-fsa.github.io/sherpa/onnx/tts/pocket.html) · [Sherpa Kitten implementation](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.3/sherpa-onnx/csrc/offline-tts-kitten-impl.h)

## What was measured

Six original English scripts exercise a notice, personal and place names, a room number, a time and a price, punctuation, abbreviations and a longer narrative. Each preset read all six twice in separate processes on an AMD Ryzen 9 9950X, Windows x64, with four CPU threads. The first clip is the 23-word notice. The first-clip column includes library imports, model loading and inference. A fresh process can still benefit from the OS disk cache. The steady ratio divides synthesis seconds for the remaining five scripts by their generated audio seconds. Peak memory is the larger sampled process-tree working set across the two trials in MiB. [Scripts and exact references](../../tests/fixtures/narration/scripts.json) · [Synthesis harness](../../tests/bench_narration_synthesis.py)

| Engine and preset | Word edits / 169, runs 1 and 2 | First clip seconds | Steady ratio | Peak MiB |
| --- | ---: | ---: | ---: | ---: |
| Kokoro v1 Q8, Heart | 1 / 1 | 2.23 / 1.58 | .122 / .123 | 849 |
| Kokoro v1 Q8, Michael | 1 / 1 | 1.73 / 1.73 | .125 / .126 | 932 |
| KittenTTS 2 Nano INT4, Eleanor | 0 / 0 | 4.04 / 4.17 | .033 / .031 | 660 |
| KittenTTS 2 Nano INT8, Eleanor | 0 / 0 | 27.94 / 4.02 | .031 / .031 | 705 |
| Pocket TTS 18M, Alba | 5 / 7 | 20.19 / 3.27 | .074 / .081 | 671 |
| Pocket TTS 18M, Alba with number normalization | 5 / 2 | 3.10 / 2.99 | .074 / .075 | 610 |
| Kitten Nano 0.8 Q8, dictionary, Bella | 14 / 14 | 2.37 / 2.36 | .139 / .138 | 561 |
| Kitten Nano 0.8 Q8, dictionary, Jasper | 14 / 14 | 1.85 / 1.86 | .134 / .134 | 551 |
| Kitten Nano 0.8 Q8, English phonemes, Bella | 1 / 1 | 3.12 / 2.36 | .138 / .142 | 535 |
| Kitten Nano 0.8 Q8, English phonemes, Jasper | 6 / 6 | 1.91 / 1.89 | .130 / .132 | 514 |

All WAVs were transcribed independently with faster-whisper 1.2.1, CTranslate2 4.9.2 and small.en, CPU INT8, beam size 5, English, with VAD and previous-segment conditioning disabled. FFmpeg 9.1 decoded the WAVs to 16 kHz mono. References and transcripts use the same normalization for numbers, prices and abbreviations. Heart’s only disagreement was “Patel” transcribed as “Petel”. Michael’s was an extra “to” in the long passage. Both voices transcribed the notice, names passage and numbers passage correctly. These are speech-recognition disagreements. A listener may judge pronunciation or naturalness differently. A reproducible blind comparison is provided, and no human ratings were collected for this decision. [Recognizer revision](https://huggingface.co/Systran/faster-whisper-small.en/tree/d1d751a5f8271d482d14ca55d9e2deeebbae577f) · [Scoring and listening harness](../../tests/bench_narration.py)

## Runtimes, distribution size and licensing

| Candidate | Materialize offline | Measured install |
| --- | --- | ---: |
| Kokoro v1 Q8 | Graph, tokenizer, two voice tables, ONNX Runtime 1.32.0, NumPy, Phonemizer 3.6.0 and espeakng-loader 0.2.4. Apache-2.0 weights. | 93.41 MB pack + 115.61 MB runtime |
| KittenTTS 2 Nano | November 2026 English INT4 or INT8 graph, voices, vocabulary, English dictionary and G2P BART files. KittenML 0.9.9 with its English frontend, PyTorch 2.15.0, spaCy 3.8.18, en_core_web_sm 3.8.0, Misaki 0.9.4 and Transformers 5.26.0. See the model card for the Apache-2.0 weights. | 20.51 / 29.04 MB assets + 972.70 MB exercised environment |
| Pocket TTS 18M | Pocket TTS 4.0.1 with the October `english_18m_2026-10` checkpoint, tokenizer and Alba embedding. Both runs used the public preset-only Kyutai weights, credited under CC BY 4.0. | 115.95 MB assets + 724.77 MB runtime |
| Kitten Nano 0.8 via Sherpa-ONNX | Sherpa-ONNX 2.0.3 with a Q8 graph, voice table and tokens. Dictionary mode used the US English lexicon. The alternative fed eSpeak phonemes and normalized numbers. The dictionary mode dropped words including “workspace” and misread numbers. | About 129 MB with the dictionary or 143 MB with the phoneme frontend |

Figures are decimal MB of installed files on the reference machine. They exclude the Python interpreter and evaluation instrumentation. Some runtime dependencies are shared with other toolbox tasks. Fresh-worker time and peak memory were measured separately from disk usage. In the packaged implementation the graph is loaded from a verified ZIP. The two additional Heart runs from that pack peaked at 939 MiB, generated the first notice in 1.86 and 1.77 s, and reproduced the comparison notice byte for byte. [Runtime API](https://onnxruntime.ai/docs/api/python/api_summary.html) · [Phonemizer API](https://bootphon.github.io/phonemizer/api_reference.html) · [Software and model notices](../../THIRD_PARTY.md)

The graph takes a padded phoneme sequence and a style vector from the selected voice table. The worker uses the publisher’s length-indexed style selection, splits longer text on sentence or word boundaries, and refuses an overlong uninterrupted word. It checks the complete pack before inference and reopens the PCM file before publication. Missing runtime, native library or voices have setup hints in the catalog. The agent cannot select a model path. [Publisher’s style selection](https://github.com/hexgrad/kokoro/blob/dfb907a02bba8152ca444717ca5d78747ccb4bec/kokoro.js/src/kokoro.js) · [Exact asset digests](../../src/a_toolbox/models.py) · [Export checks](../../tests/test_narration.py)

## Reproduce or challenge the choice

Install the optional narration and test extras. Put the verified `kokoro-en-v1-q8.zip` from `a-toolbox models install kokoro-en-v1-q8` in a local assets directory. Use one environment per alternative, with the project importable (an editable install or `PYTHONPATH=src`), NumPy and psutil. The following commands generate new WAVs, transcripts and a blind listening page. Run the scoring command with `faster-whisper==1.2.1`, `ctranslate2==4.9.2`, `num2words==0.5.14` and the local recognizer snapshot. The corpus, generated WAVs and model paths stay on the machine.

```sh
python tests/bench_narration_synthesis.py kokoro heart --assets ./assets --runs ./runs
python tests/bench_narration_synthesis.py kokoro michael --assets ./assets --runs ./runs
python tests/bench_narration.py score --runs ./runs --recognizer ./small.en --ffmpeg ffmpeg
python tests/bench_narration.py listen --runs ./runs --output ./listening kokoro-heart-1 kokoro-michael-1
```

For KittenTTS 2, stage the two English graphs, `voices_en.npz`, `config.json`, `vocab.json` and the complete English `g2p` subtree in `assets/kitten`. Use `kitten-int4 Eleanor` or `kitten-int8 Eleanor`. For Pocket, stage the model, tokenizer and Alba embedding under `assets/pocket/languages/english_18m_2026-10` and run `pocket alba` or `pocket-normalized alba`. The harness reads the configuration shipped with 4.0.1 and fixes the random seed per trial. [KittenTTS 2 frontend and installation](https://github.com/KittenML/KittenTTS/blob/c9b069436628a030165135e2d2570c210e3c74aa/docs/kitten-tts-2-tiny.md) · [Kitten model revision](https://huggingface.co/KittenML/kitten-tts-2-nano/tree/0843ae614780b04e4260c91b601e374c4b81250d) · [Pocket 4.0.1](https://github.com/kyutai-labs/pocket-tts/tree/v4.0.1) · [Alba preset revision](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/tree/0fc18535ef60b43603130f82832a2b6dbbe6b04b/languages/english_18m_2026-10)

For Kitten Nano 0.8, extract `model.int8.onnx`, `voices.bin` and `tokens.txt` from the official `kitten-nano-en-v0_8-int8.tar.bz2` into `assets/kitten08`. The tarball SHA-256 is `6fa5be852612ce761094ba74ee6123b4fc4acfefa79bf64dc63acae4a83af2fd`. For dictionary mode also supply `lexicon-en-us.txt` with SHA-256 `8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a`. Run `sherpa Bella` and `sherpa Jasper`, then repeat with `sherpa-phones` using the qualified phonemizer. [Official model assets](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models) · [Pinned conversion mirror](https://huggingface.co/tecmage/kitten-nano-en-v0_8-int8/tree/607f1ea01eb58c1d829022db2191419fa69f35f1)

Reopen the decision if a maintained lightweight KittenTTS 2 frontend retains its names and numbers results, if independent listeners consistently prefer another preset on this workload, or if the target hardware, language or script length changes. Script length, the narrow corpus and measurements from one CPU limit how far these results generalize. [Project selection criteria](../technology-selection.md)
