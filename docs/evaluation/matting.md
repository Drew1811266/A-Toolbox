# Background removal on a local CPU

Decision of 5 December 2026 for A-Toolbox 0.3.0. The optional `image_remove_background(path)` tool accepts a still JPEG or PNG and exports an RGBA PNG at its displayed size. We selected the 768 × 768 FP16-weight conversion of **BiRefNet Lite matting** for portraits and photos of one opaque product. The published checkpoint and its ONNX conversion use the MIT license. The operator installs the graph once. A fresh CPU worker reads the verified local file on each call. [Original checkpoint](https://huggingface.co/ZhengPeng7/BiRefNet_lite-matting/blob/99c33412e3f58e1f33187abdc8c435c645243690/README.md) · [Pinned graph and conversion notes](https://huggingface.co/FixedSeed/lattice-vision/tree/05b78163725b64f55203468f26117cffd2d0de0b) · [License notice](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/LICENSE-BiRefNet-MIT.txt)

## Measurements

Six face-blurred portrait photos have real reference alpha mattes. Six product scenes show three objects on two backgrounds each. Every graph processed all 12 cases twice. Intersection over union (IoU) uses an alpha threshold of 0.5. Mean absolute error (MAE) is on a 0–1 alpha scale. Edge MAE includes a seven-pixel-wide neighborhood crossing that threshold and all reference pixels with alpha strictly between 0.05 and 0.95. Metrics below are means per image, grouped by subject. Higher IoU and lower error are better. [Comparison code](../../tests/bench_matting.py)

| Graph | Portrait IoU | Portrait MAE | Portrait edge MAE | Product IoU | Product MAE | Product edge MAE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| U²-Net small | .9604 | .0154 | .2323 | .9931 | .0064 | .1126 |
| MODNet FP32 | .9858 | .0073 | .1695 | .9069 | .0580 | .0807 |
| MODNet Q8 | .7329 | .0651 | .2439 | .2071 | .4252 | .3837 |
| BiRefNet Lite matting 512 | .9878 | .0057 | .1516 | .9958 | .0037 | .0683 |
| **BiRefNet Lite matting 768** | **.9912** | **.0039** | **.1140** | **.9968** | **.0027** | **.0547** |
| BiRefNet Lite matting 1024 | .9916 | .0034 | .1050 | .9971 | .0028 | .0490 |
| BiRefNet Lite general 1024 | .9918 | .0033 | .1012 | .9925 | .0042 | .0449 |

Each trial started a new Python process and loaded the graph once. The per-image time includes preparation, inference and scaling the alpha back to the source size. Peak working set samples the benchmark process and its children across the 12-image pass and includes image scoring. The production tool loads the model for each export. Times are specific to Windows 11 x64, an AMD Ryzen 9 9950X, four inference threads and ONNX Runtime 1.32.0 on its CPU execution provider. [Runtime release and wheels](https://pypi.org/project/onnxruntime/1.32.0/) · [Thread settings](https://onnxruntime.ai/docs/performance/tune-performance/threading.html)

| Graph | Download, MB | Cold initialization, s (two trials) | Mean seconds per image (two trials) | Highest observed working set, MiB |
| --- | ---: | ---: | ---: | ---: |
| U²-Net small | 4.6 | 0.22 / 0.18 | 0.07 / 0.07 | 566 |
| MODNet FP32 | 25.9 | 0.18 / 0.19 | 0.10 / 0.10 | 369 |
| MODNet Q8 | 6.6 | 0.18 / 0.18 | 0.17 / 0.17 | 459 |
| BiRefNet Lite matting 512 | 92.4 | 0.75 / 0.74 | 1.01 / 1.01 | 1,259 |
| **BiRefNet Lite matting 768** | **95.0** | **0.81 / 0.77** | **2.74 / 2.73** | **2,944** |
| BiRefNet Lite matting 1024 | 99.0 | 0.84 / 0.85 | 4.16 / 4.11 | 5,038 |
| BiRefNet Lite general 1024 | 224.0 | 1.50 / 1.43 | 3.75 / 3.78 | 12,082 |

Moving from 512 to 768 reduced portrait edge error by 25% and product edge error by 20%. Increasing the same matting model to 1024 improved edge error by a further 8% on portraits and 10% on products. It used 71% more peak memory and took about 1.5 times as long. The 1024 general model gave the lowest edge error in both groups, together with a 224 MB download, nearly 12 GiB peak working set and lower whole-product overlap. The 768 graph retained the opening in the mug handle, the thin controller cable and fine strands around a portrait when composited over both light and dark backgrounds. MODNet FP32 worked well on portraits and lost foreground on one controller. Its quantized conversion produced poor coverage in both groups. The evidence covers six portraits and three distinct products. Glass, veils, groups and scenes that require choosing between subjects need separate trials.

On CPython 3.13, the selected graph occupies 95,043,507 bytes. ONNX Runtime, NumPy, flatbuffers, protobuf and packaging occupied 94,959,815 bytes of installed files on this machine. Together they total about 190 MB, excluding the interpreter and the existing Pillow image extra. Some runtime dependencies may already be present. In the project MCP session, a new worker produced the 640 × 512 mug PNG in 3.24 s. Resizing its returned path to 320 × 256 took 0.14 s. The export had 187,983 fully transparent pixels and 11,439 partially transparent pixels. [Project acceptance check](../../tests/acceptance.py)

## Why these candidates

The upstream BiRefNet project publishes separate general and matting checkpoints. The rembg project supports the family, and FixedSeed's Lattice desktop project publishes 512, 768 and 1024 conversions of the matting checkpoint. The converter reports portrait MSE × 1,000 of 5.10 at 512 and 3.60 at 768 on 100 P3M-500-NP images. Our measurements use a different split and metric. A separate public comparison evaluates general BiRefNet models on product photographs. The scores above are for the seven exact graph files below. [Upstream BiRefNet](https://github.com/ZhengPeng7/BiRefNet) · [Lattice conversion and benchmark](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/README.md) · [rembg model list](https://github.com/danielgatis/rembg#models) · [Independent product comparison](https://github.com/alicemuzum/background_removal_benchmark)

MODNet supplies a portrait-focused baseline and U²-Net small tests the cost of a compact general saliency graph. Two further candidates were screened at selection time. Bria RMBG-3.0 publishes noncommercial terms for its downloadable weights. The withoutBG Open Weights pipeline adds multiple components, each with its own provenance and runtime footprint. A later trial can revisit that pipeline for complex transparency, or a smaller graph for low-memory machines. [MODNet](https://github.com/ZHKKKe/MODNet) · [U²-Net](https://github.com/xuebinqin/U-2-Net) · [Bria model card](https://huggingface.co/briaai/RMBG-3.0) · [withoutBG model card](https://huggingface.co/withoutbg/withoutbg-openweights-onnx)

The deployed worker normalizes RGB using the graph's published ImageNet statistics and applies a sigmoid to its output logits. Existing alpha caps the inferred opacity. The PNG retains source RGB, so background color in semi-transparent edge pixels can remain visible on a different backdrop. Each result reports the exact graph revision and SHA-256. [Worker implementation](../../src/a_toolbox/providers/matting.py) · [Pinned model registry](../../src/a_toolbox/models.py)

## Reproduce the comparison

Use an evaluation environment with Pillow 13.0.0, NumPy 2.5.5, ONNX Runtime 1.32.0, psutil 7.2.2 and PyArrow 26.0.1. The last two packages are used by the benchmark harness. Save each graph in the assets directory using the local filename below. Verify the SHA-256 before running.

| Local filename | Pinned download directory | SHA-256 |
| --- | --- | --- |
| `u2netp.onnx` | [U²-Net small](https://huggingface.co/nfa04/u2netp-onnx/tree/8e72726f035efc3d1918c96b020d536f2b69ba0c) | `309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8` |
| `modnet-fp32.onnx` | [MODNet FP32](https://huggingface.co/Xenova/modnet/blob/fa2fa546052fba4c08921230a26cc69a333fca12/onnx/model.onnx) | `07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9` |
| `modnet-q8.onnx` | [MODNet quantized](https://huggingface.co/Xenova/modnet/blob/fa2fa546052fba4c08921230a26cc69a333fca12/onnx/model_quantized.onnx) | `92e49898c3e05a6d7a944fc67a8cb87c4aad754ffb6ebd949528c7d1105fee3a` |
| `birefnet-lite-matting.onnx` | [512 FP16](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/birefnet-lite-matting-512-fp16.onnx) | `bf254b3b1449f4b39d2305ca43b577f3d98f097a21c84b9de35b8aebf4293fe2` |
| `birefnet-lite-matting-768.onnx` | [768 FP16](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/birefnet-lite-matting-768-fp16.onnx) | `5cd18865d2b548c41f2202b889af4240490cce72c63439691c66252fcad01176` |
| `birefnet-lite-matting-1024.onnx` | [1024 FP16](https://huggingface.co/FixedSeed/lattice-vision/blob/05b78163725b64f55203468f26117cffd2d0de0b/birefnet-lite-matting-1024-fp16.onnx) | `7e17ba063a09305b3d7864a3207307c73dfa8d3778ac625a0145f117372608f3` |
| `birefnet-lite.onnx` | [General FP32](https://huggingface.co/onnx-community/BiRefNet_lite-ONNX/blob/de15b22ba131738a16dff04aab8bdf8dc32e3ac1/onnx/model.onnx) | `5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333` |

Prepare the following evaluation assets in the same directory.

- **Portraits.** Obtain the P3M-500-P test split under its research-use agreement. Save `P3M_500_P-00000-of-00001.parquet` from the pinned mirror as `P3M_500_P.parquet`. The harness reads the first six original JPEG/PNG pairs in row order and fits them to a maximum edge of 1024. Credit to Jizhizi Li, Sihan Ma, Jing Zhang and Dacheng Tao, *Privacy-Preserving Portrait Matting*, ACM Multimedia 2021. [Authors and dataset](https://github.com/JizhiziLi/P3M) · [Dataset terms](https://jizhizili.github.io/files/p3m_dataset_agreement/P3M-10k_Dataset_Release_Agreement.pdf) · [Pinned test shard](https://huggingface.co/datasets/nobg/P3M-10K/blob/aaf6d9e153512212d180890b722a704b250aeb93/data/P3M_500_P-00000-of-00001.parquet)
- **Products.** Render the project's original ceramic mug as `mug.png`. Download the original transparent PNG photographs by Evan-Amos as `nes.png` and `gamepad.png` from their public-domain file pages. The harness fits each object to 640 × 512 and composites it over two repeatable backgrounds. It keeps each source alpha as the reference. [Mug generator](../../tests/fixtures/matting/README.md) · [NES controller](https://commons.wikimedia.org/wiki/File:Nintendo-Entertainment-System-NES-Controller-FL.png) · [Xbox 360 controller](https://commons.wikimedia.org/wiki/File:Xbox-360-S-Controller.png)

```sh
python tests/bench_matting.py prepare --assets .work/matting --cases .work/matting/cases
python tests/bench_matting.py compare --assets .work/matting --cases .work/matting/cases --previews .work/matting/predictions
```

Each comparison emits one JSON record per fresh process with per-image times, IoU, alpha and edge errors, initialization time and peak memory. For a future default, repeat on these same cases and add reference mattes for the subject class or hardware the candidate is intended to improve.
