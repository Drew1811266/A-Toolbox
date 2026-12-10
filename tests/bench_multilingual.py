"""Compare installed Whisper packs on the first two complete FLEURS dev recordings per locale."""

import argparse
import csv
import json
import shutil
import tarfile
import tempfile
import threading
import time
import unicodedata
from collections import defaultdict
from pathlib import Path

import psutil

from a_toolbox import models
from a_toolbox.config import Settings
from a_toolbox.contracts import WorkerContext
from a_toolbox.providers import media

LOCALES = {
    "en": "en_us",
    "zh": "cmn_hans_cn",
    "es": "es_419",
    "fr": "fr_fr",
    "ja": "ja_jp",
    "ko": "ko_kr",
}


def units(text, language):
    clean = "".join(
        c if c.isalnum() else " " for c in unicodedata.normalize("NFKC", text).lower()
    )
    return (
        list("".join(clean.split()))
        if language in ("zh", "ja", "ko")
        else clean.split()
    )


def distance(reference, actual):
    row = list(range(len(actual) + 1))
    for i, ref in enumerate(reference, 1):
        new = [i]
        for j, val in enumerate(actual, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (ref != val)))
        row = new
    return row[-1]


def measure(folder, options):
    settings = Settings.load(Path.cwd(), options.config)
    model = models.PACKS[options.model]
    ctx = WorkerContext(
        {k: settings.executable(k) for k in ("ffmpeg", "ffprobe", "whisper-cli")},
        {"speech_model": options.model, "whisper.cpp": "1.9.6"},
        40_000_000,
        128 << 20,
        speech_model=str(settings.model_directory / model.filename),
    )
    stats = defaultdict(lambda: [0, 0])
    for lang, locale in LOCALES.items():
        with (folder / (locale + ".tsv")).open(encoding="utf-8") as labels:
            reference = {
                row[1]: row[3]
                for row in csv.reader(labels, delimiter="\t", quoting=csv.QUOTE_NONE)
            }
        done = 0
        with tarfile.open(folder / (locale + ".part"), "r|gz") as audio:
            for member in audio:
                key = Path(member.name).name
                if not member.isfile() or key not in reference:
                    continue
                with tempfile.TemporaryDirectory(prefix="subtitle-bench-") as temp:
                    path = Path(temp) / "recording.wav"
                    with path.open("wb") as dst:
                        shutil.copyfileobj(audio.extractfile(member), dst)
                    peak = [0]
                    stop = threading.Event()

                    def sample(stop=stop, peak=peak):
                        process = psutil.Process()
                        while not stop.is_set():
                            try:
                                size = sum(
                                    p.memory_info().rss
                                    for p in [
                                        process,
                                        *process.children(recursive=True),
                                    ]
                                )
                                peak[0] = max(peak[0], size)
                            except psutil.NoSuchProcess:
                                pass
                            stop.wait(0.05)

                    monitor = threading.Thread(target=sample)
                    monitor.start()
                    start = time.perf_counter()
                    output = Path(temp) / "result.srt"
                    try:
                        result = media.run(
                            "media_generate_subtitles",
                            path,
                            output,
                            {"language": lang},
                            ctx,
                        )
                    finally:
                        stop.set()
                        monitor.join()
                    spoken = " ".join(
                        line
                        for line in output.read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.isdigit() and "-->" not in line
                    )
                    truth = units(reference[key], lang)
                    edits = distance(truth, units(spoken, lang))
                    stats[lang][0] += edits
                    stats[lang][1] += len(truth)
                    print(
                        json.dumps(
                            {
                                "language": lang,
                                "file": key,
                                "model": options.model,
                                "edits": edits,
                                "units": len(truth),
                                "seconds": round(time.perf_counter() - start, 2),
                                "peak_mib": round(peak[0] / 2**20),
                                "duration_ms": result.properties["duration_ms"],
                                "first_ms": result.properties["first_cue_ms"],
                                "last_ms": result.properties["last_cue_end_ms"],
                            }
                        ),
                        flush=True,
                    )
                done += 1
                if done == 2:
                    break
        assert done == 2, locale
    print(json.dumps({"aggregate": dict(stats), "model": options.model}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "corpus",
        type=Path,
        help="Directory of <locale>.tsv and initial gzip tar bytes named <locale>.part.",
    )
    parser.add_argument("--config", type=Path, default=Path(".a-toolbox.local.toml"))
    parser.add_argument("--model", choices=models.SPEECH_PACKS, default=models.DEFAULT)
    args = parser.parse_args()
    measure(args.corpus, args)
