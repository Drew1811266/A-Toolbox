"""Optional local engine comparison. See docs/evaluation/spoken-video.md for artifacts and versions."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
CLIPS = ROOT / "tests/fixtures/spoken"
CUTS = {"briefing.mp4": [48, 102], "vfr-cuts.mp4": [14, 32], "flash-pan.mp4": []}
ASR = ("whisper-base", "whisper-tiny", "moonshine")
JFK = "and so my fellow americans ask not what your country can do for you ask what you can do for your country"


def edits(reference, actual):
    previous = list(range(len(actual) + 1))
    for i, wanted in enumerate(reference, 1):
        current = [i]
        for j, word in enumerate(actual, 1):
            current.append(
                min(
                    current[-1] + 1, previous[j] + 1, previous[j - 1] + (word != wanted)
                )
            )
        previous = current
    return previous[-1]


def transnet(path, args):
    import numpy as np
    import onnxruntime as ort

    data = subprocess.check_output(
        [
            args.ffmpeg,
            "-v",
            "error",
            "-i",
            str(path),
            "-an",
            "-vf",
            "scale=48:27",
            "-pix_fmt",
            "rgb24",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    frames = np.frombuffer(data, np.uint8).reshape(-1, 27, 48, 3)
    padded = np.pad(frames, ((25, 75), (0, 0), (0, 0), (0, 0)), mode="edge")
    config = ort.SessionOptions()
    config.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(args.assets / "transnet-eval.onnx"),
        sess_options=config,
        providers=["CPUExecutionProvider"],
    )
    predictions = []
    for index in range(0, len(frames), 50):
        window = padded[index : index + 100][None].astype("float32")
        predictions.extend(session.run(None, {"input": window})[0][0, 25:75, 0])
    # The first frame after a run of transition predictions starts the incoming shot.
    positives = np.asarray(predictions[: len(frames)]) > 0.5
    return (np.flatnonzero(positives[:-1] & ~positives[1:]) + 1).tolist()


def child(args):
    engine, source = args.one
    if engine in ASR:
        wav = args.assets / source
        if engine == "moonshine":
            import numpy as np
            from moonshine_voice.download import ModelArch
            from moonshine_voice.transcriber import Transcriber

            with wave.open(str(wav)) as f:
                data = (
                    np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(
                        "float32"
                    )
                    / 32768
                )
                rate = f.getframerate()
            model = Transcriber(args.moonshine, ModelArch.TINY_STREAMING)
            lines = model.transcribe_without_streaming(data.tolist(), rate).lines
            return [
                [
                    round(line.start_time * 1000),
                    round((line.start_time + line.duration) * 1000),
                    line.text,
                ]
                for line in lines
            ]
        with tempfile.TemporaryDirectory() as temp:
            prefix = Path(temp) / "result"
            model = args.assets / f"ggml-{engine.removeprefix('whisper-')}-q5_1.bin"
            subprocess.run(
                [
                    args.whisper,
                    "-m",
                    str(model),
                    "-f",
                    str(wav),
                    "-l",
                    "en",
                    "-ng",
                    "-t",
                    "4",
                    "--max-context",
                    str(args.whisper_context),
                    "-ml",
                    "48",
                    "-sow",
                    "-sns",
                    "-oj",
                    "-of",
                    str(prefix),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return [
                [line["offsets"]["from"], line["offsets"]["to"], line["text"].strip()]
                for line in json.loads(prefix.with_suffix(".json").read_bytes())[
                    "transcription"
                ]
            ]
    path = CLIPS / source
    if engine == "pyscenedetect":
        from scenedetect import detect
        from scenedetect.detectors import ContentDetector

        return [
            start.frame_num
            for start, _ in detect(
                path, ContentDetector(min_scene_len=2), start_in_scene=True
            )[1:]
        ]
    if engine == "transnet":
        return transnet(path, args)
    sys.path.insert(0, str(ROOT / "src"))
    from a_toolbox.providers.cuts import detect
    from a_toolbox.providers.media import stream_info

    options, streams = stream_info(path, args.ffprobe)
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "cuts.json"
        detect(
            args.ffmpeg,
            path,
            out,
            {},
            SimpleNamespace(max_pixels=40_000_000),
            options,
            streams,
        )
        return [entry["frame_index"] for entry in json.loads(out.read_bytes())["cuts"]]


def measure(args):
    import psutil

    references = {"jfk.wav": JFK}
    for row in (args.assets / "trans.txt").read_text().splitlines():
        name, line = row.split(maxsplit=1)
        if name in {"0.wav", "1.wav"}:
            references[name] = line
    for engine in ("ffmpeg", "pyscenedetect", "transnet", *ASR):
        for source in references if engine in ASR else CUTS:
            for attempt in range(2):
                cmd = [sys.executable, __file__, *sys.argv[1:], "--one", engine, source]
                peak = 0
                start = time.perf_counter()
                with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
                    root = psutil.Process(proc.pid)
                    while proc.poll() is None:
                        try:
                            peak = max(
                                peak,
                                sum(
                                    p.memory_info().rss
                                    for p in [root, *root.children(recursive=True)]
                                    if p.is_running()
                                ),
                            )
                        except psutil.Error:
                            pass
                        time.sleep(0.01)
                    output = proc.stdout.read()
                    if proc.returncode:
                        raise RuntimeError(f"{engine} failed for {source}")
                seconds = time.perf_counter() - start
                value = json.loads(output.splitlines()[-1])
                row = {
                    "engine": engine,
                    "source": source,
                    "trial": attempt + 1,
                    "seconds": round(seconds, 3),
                    "peak_mib": round(peak / 2**20, 1),
                    "result": value,
                }
                if engine in ASR:
                    ref = re.findall(r"[a-z0-9']+", references[source].lower())
                    hypothesis = re.findall(
                        r"[a-z0-9']+", " ".join(line[2] for line in value).lower()
                    )
                    row.update(errors=edits(ref, hypothesis), words=len(ref))
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "ffmpeg", "ffprobe", "whisper", "moonshine"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument(
        "--whisper-context",
        type=int,
        choices=(-1, 0),
        default=0,
        help="Use 0 for the current decoder or -1 to reproduce the 0.2.0 comparison.",
    )
    parser.add_argument("--one", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        print(json.dumps(child(args)))
    else:
        measure(args)
