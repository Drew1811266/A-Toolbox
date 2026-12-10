# Longer multilingual subtitles

Evaluated 10 December 2026 using whisper.cpp 1.9.6 on Windows x64 with a Ryzen 9 9950X, four CPU inference threads, FFmpeg 9.1 and CPython 3.13.15. The tool uses an explicit spoken language and puts its SRT cues on the source playback timeline. A recording can contain up to 1,800 seconds of decoded audio.

## Recognition on recorded speech

The comparison used the first two complete named recordings in each FLEURS development audio archive, joined to its published transcript by filename. All three models transcribed the same twelve recordings. English, Spanish and French use word error rate. Chinese, Japanese and Korean use character error rate. The comparison applies Unicode normalization and removes punctuation and spacing for character scoring. Chinese scores include differences between simplified and traditional characters. Lower percentages indicate fewer insertions, deletions and substitutions. [Pinned FLEURS corpus and license](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd) · [Comparison script](../../tests/bench_multilingual.py)

| Speech | Reference units | Tiny Q5_1 | Base Q5_1 | Small Q5_1 |
| --- | ---: | ---: | ---: | ---: |
| English | 48 words | 25.0% | 14.6% | 12.5% |
| Chinese | 79 characters | 50.6% | 31.6% | 24.1% |
| Spanish | 48 words | 10.4% | 6.2% | 4.2% |
| French | 64 words | 32.8% | 21.9% | 17.2% |
| Japanese | 127 characters | 35.4% | 15.7% | 5.5% |
| Korean | 82 characters | 31.7% | 13.4% | 12.2% |

| Pack | Installed model | Time per recording | Peak resident memory including engines |
| --- | ---: | ---: | ---: |
| Tiny | 32.2 MB | 0.40–0.67 s | 202–208 MiB |
| Base | 59.7 MB | 0.66–1.06 s | 269–277 MiB |
| Small | 190.1 MB | 1.95–2.98 s | 537–542 MiB |

The test launched a fresh recognizer for each recording. Existing installations retain Base and the default language is English. Small is the accuracy option, with a pinned 190,085,487-byte graph and SHA-256 `ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb`. The small sample gives a reproducible selection signal. Performance on spontaneous conversation, overlapping voices, dialects and background music needs a broader listening study. [Pinned multilingual weights](https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1) · [Earlier English timing checks](spoken-video.md)

## Timeline and resource checks

A 30-minute Japanese WAV built by repeating a real FLEURS utterance produced 207 cues in 86.22 seconds with Base, with a 404 MiB peak across the calling process and its children. The last cue ended at 29:57.825. This exercises continuous speech across 16 decoder calls. A separate 30-minute fixture places the public-domain English passage at 3, 117 and 1,788 seconds. Each occurrence contained the expected word at its own position, including the one crossing a nominal chunk boundary. The suite checks silent audio, missing audio, a delayed audio track, strict cue ordering and the over-duration refusal. [Long timeline regression](../../tests/test_long_subtitles.py) · [Media timing regressions](../../tests/test_spoken.py)

The worker decodes mono 16 kHz PCM into a bounded private file, chooses quiet boundaries near two-minute intervals and skips digitally silent passages while retaining their source offsets. The configured worker and MCP timeouts control the full job. Retrying creates a fresh export.

## Alternative evaluated

Qwen3-ASR-0.6B with qwen-asr 0.0.6 supports multilingual recognition. Its documented timestamp path adds the Qwen3 forced aligner. The official ASR and aligner checkpoints inspected at this evaluation contain 1,876,091,704 and 1,835,544,544 bytes of safetensors respectively, before their runtime. These Apache-2.0 candidates remain worth testing for recognition and alignment on noisy multilingual interviews. This release has measured local CPU timing and quality for the three Whisper packs. Qwen has no local accuracy result in this comparison. Reopen default selection when a qualified CPU speech-plus-alignment package demonstrates better recognition and comparable cue timing on the same recordings. [ASR revision](https://huggingface.co/Qwen/Qwen3-ASR-0.6B/tree/5eb144179a02acc5e5ba31e748d22b0cf3e303b0) · [Aligner revision](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B/tree/c7cbfc2048c462b0d63a45797104fc9db3ad62b7) · [Official timestamp examples](https://github.com/QwenLM/Qwen3-ASR)
