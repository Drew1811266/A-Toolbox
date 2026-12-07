# License and third-party components

A-Toolbox's original Python, HTML, examples, documentation and synthetic test fixtures are licensed under Apache-2.0. The license text is in LICENSE. The spoken-video fixture includes a public-domain excerpt of John F. Kennedy's 1961 inaugural address. The fixture notes identify the recording, transcript and how to rebuild the clip. [Recording provenance](tests/fixtures/spoken/README.md)

The Python package declares its dependencies and includes the task catalog. Installers obtain dependencies separately under their upstream terms. The lockfile records the resolved versions.

| Component | Role and upstream terms |
| --- | --- |
| MCP Python SDK | Agent transport. [Upstream license](https://github.com/modelcontextprotocol/python-sdk/blob/main/LICENSE) |
| AnyIO | Cancellation and worker cleanup. [Upstream license](https://github.com/agronholm/anyio/blob/master/LICENSE) |
| jsonschema | Tool parameter validation. [Upstream license](https://github.com/python-jsonschema/jsonschema/blob/main/COPYING) |
| filelock | Workspace job locks. [Upstream license](https://github.com/tox-dev/filelock/blob/main/LICENSE) |
| pywin32 | Windows process containment. The wheel includes several component licenses. [Upstream license inventory](https://github.com/mhammond/pywin32#licenses) |
| Pillow | Optional image processing. [Upstream license](https://pillow.readthedocs.io/en/stable/about.html#license) |
| ONNX Runtime and NumPy | Optional CPU inference for cutouts and narration. ONNX Runtime uses the MIT license and NumPy uses the BSD 3-Clause license. Their wheels carry additional component notices. [ONNX Runtime license](https://github.com/microsoft/onnxruntime/blob/main/LICENSE) · [NumPy license](https://numpy.org/doc/stable/license.html) |
| Kokoro v1, tokenizer and preset voices | The optional English pack uses the published Apache-2.0 ONNX conversion and Heart/Michael voice assets. The operator downloads them during setup. [Original model and terms](https://huggingface.co/hexgrad/Kokoro-82M) · [Named voices](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) · [Pinned conversion](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/tree/1939ad2a8e416c0acfeecc08a694d14ef25f2231) |
| Phonemizer, espeakng-loader and eSpeak NG | The optional narration worker uses GPL-3.0-or-later Phonemizer and the GPL-licensed eSpeak NG library and language data distributed in the loader wheel. The Python loader wrapper uses the MIT license. Consult the engine's notices for individual data files. [Phonemizer terms](https://github.com/bootphon/phonemizer#license) · [Loader license](https://github.com/thewh1teagle/espeakng-loader/blob/main/LICENSE) · [eSpeak NG licenses](https://github.com/espeak-ng/espeak-ng#license) |
| BiRefNet Lite matting weights | Operator-installed FP16 ONNX conversion of the upstream MIT-licensed checkpoint. The pinned conversion includes the upstream copyright and license. [Upstream model](https://huggingface.co/ZhengPeng7/BiRefNet_lite-matting) · [Conversion license notice](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/LICENSE-BiRefNet-MIT.txt) |
| pypdf and defusedxml | Optional PDF validation and office-package parsing. [pypdf license](https://github.com/py-pdf/pypdf/blob/main/LICENSE) and [defusedxml license](https://github.com/tiran/defusedxml/blob/main/LICENSE) |
| yt-dlp | The optional `download` extra uses the 2026.12.6 Python distribution under the Unlicense. Upstream’s separate PyInstaller executables include components licensed under GPL-3.0-or-later and are distributed under those terms. [License by distribution](https://github.com/yt-dlp/yt-dlp/blob/2026.12.06/README.md#licensing) |
| yt-dlp-ejs | The matching 0.9.0 wheel supplies yt-dlp’s JavaScript helpers under the Unlicense. It includes meriyah under ISC and astring under MIT. The notices accompany the installed wheel. [EJS wheel licensing](https://pypi.org/project/yt-dlp-ejs/0.9.0/#licensing) |
| Deno | The operator supplies the local JavaScript runtime for downloads. Deno’s source uses the MIT license. [Deno license](https://github.com/denoland/deno/blob/main/LICENSE.md) |
| FFmpeg and ffprobe | Separately installed media tools. License terms depend on the selected build. [FFmpeg legal information](https://ffmpeg.org/legal.html) |
| whisper.cpp and Whisper weights | The optional local recognizer and quantized models are installed separately. The engine, original weights and converted weights identify the MIT license. [Engine license](https://github.com/ggml-org/whisper.cpp/blob/v1.9.6/LICENSE) · [Original weights](https://github.com/openai/whisper#license) · [Pinned conversion](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/README.md) |
| LibreOffice Writer | Separately installed document renderer. [LibreOffice licenses](https://www.libreoffice.org/about-us/licenses/) |

The fixture generator uses python-docx, odfpy, Pillow and an FFmpeg build with an H.264 encoder. The office fixtures request Liberation Sans by name. PDF layout testing additionally uses Poppler. [Liberation Fonts](https://github.com/liberationfonts/liberation-fonts), [Poppler](https://poppler.freedesktop.org/)

The original mug fixture was rendered in Blender. The additional portrait and product reference images used to compare models are obtained separately for evaluation under the terms of their respective sources. [Mug fixture and generator](tests/fixtures/matting/README.md) · [Evaluation data and credits](docs/evaluation/matting.md)
