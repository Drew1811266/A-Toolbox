"""Generate the six evaluation WAVs in two fresh CPU workers per selected preset."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures/narration"
PRESETS = {
    "kokoro": ("heart", "michael"),
    "kitten-int4": ("Eleanor",),
    "kitten-int8": ("Eleanor",),
    "pocket": ("alba",),
    "pocket-normalized": ("alba",),
    "sherpa": ("Bella", "Jasper"),
    "sherpa-phones": ("Bella", "Jasper"),
}


def load_synthesizer(model, voice, assets, trial, output):
    import numpy as np

    if model == "kokoro":
        from a_toolbox import models
        from a_toolbox.providers.narration import KokoroVoice

        pack = models.PACKS[models.NARRATION_MODEL]
        path = assets / pack.filename
        if not models.verified(path, pack):
            raise ValueError(f"Supply the verified {pack.filename} in {assets}.")
        with zipfile.ZipFile(path) as archive:
            engine = KokoroVoice(archive, voice)
        return lambda text: np.concatenate(list(engine.synthesize(text)))

    if model.startswith("kitten-"):
        import torch
        from kittenml.kittentts2_tiny import KittenTTS2Tiny

        torch.set_num_threads(4)
        engine = KittenTTS2Tiny(
            str(assets / "kitten"),
            backend="cpu",
            weights=model.split("-")[1],
            threads=4,
        )
        return lambda text: engine.generate(text, voice=voice)

    if model.startswith("sherpa"):
        import sherpa_onnx

        directory = assets / "kitten08"
        preset = {"Bella": 1, "Jasper": 0}[voice]
        kitten = sherpa_onnx.OfflineTtsKittenModelConfig(
            model=str(directory / "model.int8.onnx"),
            tokens=str(directory / "tokens.txt"),
            voices=str(directory / "voices.bin"),
            lexicon=str(directory / "lexicon-en-us.txt") if model == "sherpa" else "",
        )
        config = sherpa_onnx.OfflineTtsModelConfig(
            kitten=kitten, provider="cpu", num_threads=4
        )
        engine = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=config))
        if model == "sherpa":
            return lambda text: engine.generate(text, sid=preset, speed=1.0).samples

        from a_toolbox.providers.narration import create_frontend, normalize_text

        frontend = create_frontend()

        def generate(text):
            sentences = re.split(r"(?<=[.!?])\s+", normalize_text(text))
            phones = frontend.phonemize(sentences, strip=True)
            config = sherpa_onnx.GenerationConfig()
            config.sid = preset
            config.phoneme_codepoints = [
                [ord(char) for char in line] for line in phones
            ]
            return engine.generate("", config=config).samples

        return generate

    import pocket_tts
    import torch
    import yaml
    from pocket_tts import TTSModel

    from a_toolbox.providers.narration import normalize_text

    torch.manual_seed(20261205 + trial)
    torch.set_num_threads(4)
    directory = assets / "pocket/languages/english_18m_2026-10"
    reference = Path(pocket_tts.__file__).parent / "config/english_18m_2026-10.yaml"
    config = yaml.safe_load(reference.read_text(encoding="utf-8"))
    config["weights_path"] = config["weights_path_without_voice_cloning"] = str(
        directory / "model.safetensors"
    )
    config["flow_lm"]["lookup_table"]["tokenizer_path"] = str(
        directory / "tokenizer.model"
    )
    local_config = output / "pocket-local.yaml"
    local_config.write_text(yaml.safe_dump(config), encoding="utf-8")
    engine = TTSModel.load_model(config=local_config)
    state = engine.get_state_for_audio_prompt(
        directory / "embeddings" / (voice + ".safetensors")
    )

    def generate(text):
        script = normalize_text(text) if model == "pocket-normalized" else text
        return (
            engine.generate_audio(state, script, copy_state=True).detach().cpu().numpy()
        )

    return generate


def run_trial(args, output):
    started = time.perf_counter()
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        OMP_NUM_THREADS="4",
        MKL_NUM_THREADS="4",
    )
    import numpy as np

    from a_toolbox.providers.narration import SAMPLE_RATE, write_wave

    generate = load_synthesizer(
        args.model, args.voice, args.assets.resolve(), args.trial, output
    )
    result = {
        "model": args.model,
        "voice": args.voice,
        "trial": args.trial,
        "startup": time.perf_counter() - started,
        "cases": [],
    }
    for case in json.loads((FIXTURES / "scripts.json").read_text(encoding="utf-8")):
        text = (
            case.get("text")
            or (FIXTURES / case["source"]).read_text(encoding="utf-8").strip()
        )
        began = time.perf_counter()
        samples = np.asarray(generate(text), dtype=np.float32).reshape(-1)
        elapsed = time.perf_counter() - began
        props = write_wave(
            output / (case["id"] + ".wav"), [samples], SAMPLE_RATE, 128 * 1024**2
        )
        result["cases"].append(
            {
                "id": case["id"],
                "seconds": elapsed,
                "audio_s": props["samples_per_channel"] / SAMPLE_RATE,
                "raw_peak": float(np.max(np.abs(samples))),
            }
        )
    (output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


def run_fresh(args, trial):
    import psutil

    output = args.runs / f"{args.model}-{args.voice}-{trial}"
    output.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        __file__,
        args.model,
        args.voice,
        "--assets",
        str(args.assets),
        "--runs",
        str(args.runs),
        "--trial",
        str(trial),
    ]
    peak = 0
    with subprocess.Popen(command) as process:
        tracked = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                tree = [tracked, *tracked.children(recursive=True)]
                peak = max(
                    peak, sum(p.memory_info().rss for p in tree if p.is_running())
                )
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.025)
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)
    path = output / "result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    result["peak_mib"] = peak / 2**20
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(path, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("model", choices=PRESETS)
    cli.add_argument("voice")
    cli.add_argument("--assets", type=Path, required=True)
    cli.add_argument("--runs", type=Path, required=True)
    cli.add_argument("--trial", type=int, help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.voice not in PRESETS[args.model]:
        cli.error(f"Choose a voice from {', '.join(PRESETS[args.model])}.")
    if args.trial is None:
        for trial in (1, 2):
            run_fresh(args, trial)
    else:
        run_trial(args, args.runs / f"{args.model}-{args.voice}-{args.trial}")
