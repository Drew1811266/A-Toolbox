# Spoken-video fixtures

The three H.264 clips have original, programmatically drawn shots. In `briefing.mp4` the cuts are at 4 s and 8.5 s. The audio track starts after the picture. In `vfr-cuts.mp4` the incoming frames have zero-based indices 14 and 32. Their presentation times relative to the first picture are 16 × 1001 / 24000 s and 36 × 1001 / 24000 s. `flash-pan.mp4` has a moving foreground and one bright flash within a single shot.

The audio excerpt in `briefing.mp4` is John F. Kennedy's US presidential inaugural address of 20 January 1961, a US public-domain government recording. It was sourced from the whisper.cpp v1.9.6 sample. The project's original drawings and generation code use the project license. [National Archives transcript](https://www.archives.gov/milestone-documents/president-john-f-kennedys-inaugural-address) · [Recording provenance](https://commons.wikimedia.org/wiki/File:JFK_inaugural_address.ogg) · [Source WAV](https://github.com/ggml-org/whisper.cpp/blob/v1.9.6/samples/jfk.wav)

To rebuild, run `python tests/fixtures/spoken/make.py --speech /path/to/jfk.wav --ffmpeg /path/to/ffmpeg` in an environment with Pillow and an FFmpeg build with libx264.
