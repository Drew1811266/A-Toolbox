"""Reproduce the local English narration comparison. See docs/evaluation/narration.md."""

import argparse
import html
import json
import random
import re
import subprocess
import wave
from pathlib import Path

from bench_spoken import edits

FIXTURES = Path(__file__).resolve().parent / "fixtures/narration"


def words(text):
    from num2words import num2words

    def number(match):
        return num2words(int(match[0].replace(",", "")))

    def money(match):
        whole = int(match[1].replace(",", ""))
        cents = int((match[2] or "0").ljust(2, "0"))
        result = f"{whole} " + ("dollar" if whole == 1 else "dollars")
        if cents:
            result += f" and {cents} " + ("cent" if cents == 1 else "cents")
        return result

    text = text.casefold().replace("’", "'")
    text = re.sub(r"\$(\d+(?:,\d{3})*)(?:\.(\d{1,2}))?", money, text)
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", r"\1 \2", text)
    text = re.sub(r"\b\d+(?:,\d{3})*\b", number, text)
    text = re.sub(r"\bdr\.?(?=\s)", "doctor", text)
    text = re.sub(r"\bp\.?d\.?f\b", "p d f", text)
    text = re.sub(r"\bw\.?a\.?v\b", "wave", text)
    return re.findall(r"[a-z]+(?:'[a-z]+)?", text)


def score(runs, recognizer, ffmpeg):
    import numpy as np
    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(recognizer),
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        local_files_only=True,
    )
    scripts = json.loads((FIXTURES / "scripts.json").read_text(encoding="utf-8"))
    for result in sorted(runs.glob("*/result.json")):
        scores = []
        for script in scripts:
            reference = script.get("spoken") or script.get("text")
            if reference is None:
                reference = (FIXTURES / script["source"]).read_text(encoding="utf-8")
            wav = result.parent / (script["id"] + ".wav")
            raw = subprocess.check_output(
                [
                    ffmpeg,
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(wav),
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-f",
                    "f32le",
                    "pipe:1",
                ]
            )
            segments, _ = model.transcribe(
                np.frombuffer(raw, dtype="<f4"),
                language="en",
                beam_size=5,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            heard = " ".join(s.text.strip() for s in segments)
            tokens = words(reference)
            scores.append(
                {
                    "id": script["id"],
                    "words": len(tokens),
                    "edits": edits(tokens, words(heard)),
                    "transcript": heard,
                }
            )
        (result.parent / "scores.json").write_text(
            json.dumps(scores, indent=2), encoding="utf-8"
        )
        print(
            result.parent.name,
            sum(v["edits"] for v in scores),
            sum(v["words"] for v in scores),
            flush=True,
        )


def audition(runs, output, candidates):
    """Make an anonymous listening set with identical passages and a separate answer key."""
    output.mkdir(parents=True, exist_ok=True)
    order = list(candidates)
    random.Random(20261206).shuffle(order)
    key = {}
    players = []
    for i, candidate in enumerate(order):
        label = chr(ord("A") + i)
        key[label] = candidate
        with wave.open(str(output / f"{label}.wav"), "wb") as clip:
            clip.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            for stem in ("names", "numbers"):
                with wave.open(str(runs / candidate / (stem + ".wav")), "rb") as part:
                    assert (
                        part.getnchannels(),
                        part.getsampwidth(),
                        part.getframerate(),
                    ) == (1, 2, 24000)
                    clip.writeframes(part.readframes(part.getnframes()))
                if stem == "names":
                    clip.writeframes(bytes(24000))
        players.append(
            f'<p>Clip {label}<br><audio controls preload="none" aria-label="Clip {label}" '
            f'src="{label}.wav"></audio></p>'
        )
    refs = json.loads((FIXTURES / "scripts.json").read_text(encoding="utf-8"))
    reference = " ".join(
        item["text"] for item in refs if item["id"] in ("names", "numbers")
    )
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>English voice listening test</title>
  <style>
    body {{font: 17px/1.5 system-ui; max-width: 38rem; margin: 2rem auto; padding: 0 1rem}}
    audio {{width: min(100%, 25rem)}}
  </style>
</head>
<body><main>
  <h1>English voice listening test</h1>
  <p>Listen to each clip and write down the names, room number, time and price.
  Then check the reference and note any missing words or unclear pronunciations.</p>
  {"".join(players)}
  <details><summary>Show the reference text</summary><p>{html.escape(reference)}</p></details>
</main></body></html>
"""
    (output / "listen.html").write_text(page, encoding="utf-8")
    (output / "answer-key.json").write_text(json.dumps(key, indent=2), encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    scoring = modes.add_parser("score")
    scoring.add_argument("--runs", type=Path, required=True)
    scoring.add_argument("--recognizer", type=Path, required=True)
    scoring.add_argument("--ffmpeg", default="ffmpeg")
    listen = modes.add_parser("listen")
    listen.add_argument("--runs", type=Path, required=True)
    listen.add_argument("--output", type=Path, required=True)
    listen.add_argument("candidates", nargs="+")
    args = cli.parse_args()
    if args.mode == "score":
        score(args.runs, args.recognizer, args.ffmpeg)
    else:
        audition(args.runs, args.output, args.candidates)
