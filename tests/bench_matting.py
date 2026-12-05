"""Optional CPU comparison for still-image cutouts. See docs/evaluation/matting.md."""

import argparse
import io
import json
import subprocess
import sys
import time
from pathlib import Path

MODELS = (
    "u2netp",
    "modnet-q8",
    "modnet-fp32",
    "birefnet-lite",
    "birefnet-lite-matting",
    "birefnet-lite-matting-768",
    "birefnet-lite-matting-1024",
)


def prepare(assets, cases):
    import pyarrow.parquet as pq
    from fixtures.matting.make import composite
    from PIL import Image

    cases.mkdir(parents=True, exist_ok=True)
    parquet = pq.ParquetFile(assets / "P3M_500_P.parquet")
    rows = next(
        parquet.iter_batches(batch_size=6, columns=["image", "mask"])
    ).to_pylist()
    for index, row in enumerate(rows):
        with (
            Image.open(io.BytesIO(row["image"]["bytes"])) as raw,
            Image.open(io.BytesIO(row["mask"]["bytes"])) as alpha,
        ):
            image = raw.convert("RGB")
            assert image.size == alpha.size
            image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            stem = cases / f"portrait-{index:02}"
            image.save(stem.with_suffix(".png"))
            alpha.convert("L").resize(image.size, Image.Resampling.LANCZOS).save(
                stem.with_name(stem.name + "-alpha.png")
            )
    for name in ("mug", "nes", "gamepad"):
        for background in ("studio", "wood"):
            composite(
                assets / (name + ".png"),
                cases / f"product-{name}-{background}",
                background == "wood",
            )


def estimate(session, model, image):
    import numpy as np
    from PIL import Image

    inp = session.get_inputs()[0]
    if model.startswith("modnet"):
        scale = min(512 / min(image.size), 1536 / max(image.size))
        size = tuple(max(32, int(n * scale) // 32 * 32) for n in image.size)
    else:
        size = (inp.shape[3], inp.shape[2])
    resized = image.resize(
        size,
        Image.Resampling.LANCZOS if model == "u2netp" else Image.Resampling.BILINEAR,
    )
    rgb = np.asarray(resized, dtype=np.float32)
    rgb /= max(1.0, float(rgb.max())) if model == "u2netp" else 255.0
    if model.startswith("modnet"):
        rgb = (rgb - 0.5) / 0.5
    else:
        rgb = (rgb - np.array([0.485, 0.456, 0.406], np.float32)) / np.array(
            [0.229, 0.224, 0.225], np.float32
        )
    tensor = np.ascontiguousarray(
        rgb.transpose(2, 0, 1)[None],
        dtype=np.float16 if inp.type == "tensor(float16)" else np.float32,
    )
    out = session.get_outputs()[0].name
    matte = session.run([out], {inp.name: tensor})[0][0, 0].astype(np.float32)
    if model.startswith("birefnet"):
        matte = 1.0 / (1.0 + np.exp(-np.clip(matte, -50, 50)))
    elif model == "u2netp":
        matte = (matte - matte.min()) / max(float(np.ptp(matte)), 1e-8)
    return Image.fromarray(np.rint(np.clip(matte, 0, 1) * 255).astype("uint8")).resize(
        image.size, Image.Resampling.BILINEAR
    )


def score(reference, estimate):
    import numpy as np
    from PIL import ImageFilter

    ref = np.asarray(reference, dtype=np.float32) / 255
    pred = np.asarray(estimate, dtype=np.float32) / 255
    fg, actual = ref >= 0.5, pred >= 0.5
    edge = (
        (np.asarray(reference.filter(ImageFilter.MaxFilter(7))) >= 128)
        & (np.asarray(reference.filter(ImageFilter.MinFilter(7))) < 128)
    ) | ((ref > 0.05) & (ref < 0.95))
    return {
        "iou": float((fg & actual).sum() / (fg | actual).sum()),
        "mae": float(np.abs(ref - pred).mean()),
        "edge_mae": float(np.abs(ref - pred)[edge].mean()),
    }


def trial(args, model):
    started = time.perf_counter()
    import onnxruntime as ort
    from PIL import Image

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(args.assets / (model + ".onnx")),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    init = time.perf_counter() - started
    results = []
    for ref_file in sorted(args.cases.glob("*-alpha.png")):
        stem = ref_file.name.removesuffix("-alpha.png")
        source = args.cases / (
            stem + (".png" if stem.startswith("portrait") else ".jpg")
        )
        with Image.open(source) as rgb, Image.open(ref_file) as reference:
            start = time.perf_counter()
            mask = estimate(session, model, rgb.convert("RGB"))
            elapsed = time.perf_counter() - start
            metrics = score(reference.convert("L"), mask)
            if args.previews:
                folder = args.previews / model
                folder.mkdir(parents=True, exist_ok=True)
                mask.save(folder / ref_file.name)
            results.append({"case": stem, "seconds": elapsed, **metrics})
    if len(results) != 12:
        raise ValueError("Expected six portrait cases and six product cases.")
    return {"model": model, "init_seconds": init, "cases": results}


def compare(args):
    import psutil

    for model in args.models:
        for repeat in (1, 2):
            cmd = [sys.executable, __file__, *sys.argv[1:], "--child", model]
            with subprocess.Popen(cmd, stdout=subprocess.PIPE) as process:
                observed = psutil.Process(process.pid)
                peak = 0
                while process.poll() is None:
                    try:
                        tree = [observed, *observed.children(recursive=True)]
                        peak = max(
                            peak,
                            sum(p.memory_info().rss for p in tree if p.is_running()),
                        )
                    except psutil.Error:
                        pass
                    time.sleep(0.02)
                output = process.stdout.read()
                if process.returncode:
                    raise RuntimeError(f"{model} trial failed")
            result = json.loads(output)
            print(
                json.dumps({**result, "trial": repeat, "peak_mib": peak / 2**20}),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "compare"))
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--previews", type=Path)
    parser.add_argument("--models", nargs="+", choices=MODELS, default=MODELS)
    parser.add_argument("--child", choices=MODELS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args.assets, args.cases)
    elif args.child:
        print(json.dumps(trial(args, args.child)))
    else:
        compare(args)
