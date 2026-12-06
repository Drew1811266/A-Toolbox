"""Read a short English script and publish its narration as mono PCM audio."""

import json
import re
import unicodedata
import wave
import zipfile
from pathlib import Path

import numpy as np

from a_toolbox import models
from a_toolbox.contracts import Product, ToolError

MAX_CHARACTERS = 2000
SAMPLE_RATE = 24000
MAX_PHONEMES = 510  # The graph also takes a start and an end token.


def create_frontend():
    import espeakng_loader
    from phonemizer.backend import EspeakBackend
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    EspeakWrapper.set_library(espeakng_loader.get_library_path())
    EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
    return EspeakBackend(
        "en-us",
        preserve_punctuation=True,
        with_stress=True,
        language_switch="remove-flags",
    )


def check_runtime():
    """Exercise the native libraries during discovery without constructing a model session."""
    import onnxruntime as ort

    if "CPUExecutionProvider" not in ort.get_available_providers():
        raise ImportError("The CPU inference provider is unavailable.")
    create_frontend()


def read_script(source):
    with source.open("rb") as stream:
        data = stream.read(4 * MAX_CHARACTERS + 4)
    if len(data) > 4 * MAX_CHARACTERS + 3:
        raise ToolError(
            "size_limit", f"Narration accepts up to {MAX_CHARACTERS} characters."
        )
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise ToolError(
            "invalid_file", "Save the script as a UTF-8 text file."
        ) from exc
    if len(text) > MAX_CHARACTERS:
        raise ToolError(
            "size_limit", f"Narration accepts up to {MAX_CHARACTERS} characters."
        )
    if any(c not in "\n\t" and unicodedata.category(c) in {"Cc", "Cf"} for c in text):
        raise ToolError(
            "invalid_file", "The script contains non-printing control characters."
        )
    if not any(c.isalpha() or c.isdecimal() for c in text):
        raise ToolError(
            "invalid_file", "Supply a script containing words or numbers to speak."
        )
    if any(
        c.isalpha() and not unicodedata.name(c, "").startswith("LATIN ") for c in text
    ):
        raise ToolError(
            "unsupported_format",
            "The installed narration voices read English in Latin script.",
        )
    return text.strip()


def normalize_text(text):
    def dollars(match):
        whole = int(match[1].replace(",", ""))
        fraction = match[2] or "0"
        if len(fraction) > 2:
            return f"{whole} point " + " ".join(fraction) + " dollars"
        cents = int(fraction.ljust(2, "0"))
        amount = f"{whole} " + ("dollar" if whole == 1 else "dollars")
        if cents:
            change = f"{cents} " + ("cent" if cents == 1 else "cents")
            return f"{amount} and {change}" if whole else change
        return amount

    def clock_time(match):
        hours, minutes = map(int, match.groups())
        if not minutes:
            return f"{hours} o'clock"
        return f"{hours} " + ("oh " if minutes < 10 else "") + str(minutes)

    text = text.translate(
        str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "—"})
    )
    text = re.sub(r"\bDr\.(?=\s+[A-Z])", "Doctor", text)
    text = re.sub(r"\$(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?", dollars, text)
    text = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", clock_time, text)
    text = re.sub(r"\b\d{1,3}(?:,\d{3})+\b", lambda m: m[0].replace(",", ""), text)
    return re.sub(r"(\d+)\.(\d+)", lambda m: m[1] + " point " + " ".join(m[2]), text)


def phoneme_chunks(phones):
    while len(phones) > MAX_PHONEMES:
        prefix = phones[:MAX_PHONEMES]
        stops = list(re.finditer(r"[.!?…](?=\s)", phones[: MAX_PHONEMES + 1]))
        if stops:
            split = stops[-1].end()
        elif phones[MAX_PHONEMES].isspace():
            split = MAX_PHONEMES
        elif breaks := list(re.finditer(r"\s+", prefix)):
            split = breaks[-1].end()
        else:
            raise ToolError(
                "size_limit",
                "A single word exceeds the voice model's input limit.",
                "Add spaces or expand the word into shorter words.",
            )
        yield phones[:split].strip()
        phones = phones[split:].lstrip()
    if phones:
        yield phones


class KokoroVoice:
    def __init__(self, archive, voice):
        import onnxruntime as ort

        self.version = ort.__version__
        self.frontend = create_frontend()
        self.vocab = json.loads(archive.read("tokenizer.json"))["model"]["vocab"]
        self.styles = np.frombuffer(
            archive.read(models.VOICES[voice]), dtype="<f4"
        ).reshape(510, 256)
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(
            archive.read("onnx/model_quantized.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )

    def synthesize(self, text):
        paragraphs = [
            normalize_text(" ".join(p.split()))
            for p in re.split(r"\n\s*\n", text)
            if p.strip()
        ]
        for phones in self.frontend.phonemize(paragraphs, strip=True):
            phones = phones.translate(
                str.maketrans({"ʲ": "j", "r": "ɹ", "x": "k", "ɬ": "l"})
            )
            known = "".join(c for c in phones if c in self.vocab and c != "$").strip()
            for part in phoneme_chunks(known):
                tokens = [self.vocab[c] for c in part]
                # The publisher indexes the style table by unpadded token count, capped at row 509.
                # https://github.com/hexgrad/kokoro/blob/dfb907a02bba8152ca444717ca5d78747ccb4bec/kokoro.js/src/kokoro.js
                inputs = {
                    "input_ids": np.array([[0, *tokens, 0]], dtype=np.int64),
                    "style": self.styles[min(len(tokens), 509)][None],
                    "speed": np.array([1.0], dtype=np.float32),
                }
                waveform = self.session.run(["waveform"], inputs)[0]
                if waveform.ndim != 2 or waveform.shape[0] != 1:
                    raise ToolError(
                        "invalid_output",
                        "The voice model returned an unexpected audio shape.",
                    )
                yield waveform[0]


def write_wave(output, chunks, rate, max_bytes):
    blocks = []
    frames = 0
    peak = 0.0
    for chunk in chunks:
        samples = np.asarray(chunk, dtype=np.float32)
        if samples.ndim != 1 or not samples.size or not np.isfinite(samples).all():
            raise ToolError("invalid_output", "The voice model returned invalid audio.")
        frames += samples.size
        if 44 + 2 * frames > max_bytes:
            raise ToolError(
                "size_limit", "The narration exceeds the configured output size."
            )
        peak = max(peak, float(np.max(np.abs(samples))))
        blocks.append(samples)
    if peak < 1 / 32767:
        raise ToolError("invalid_output", "The voice model returned silent audio.")
    # Apply at most one gain reduction to the whole script so sentence levels stay consistent.
    gain = min(1.0, 0.98 / peak) * 32767
    with wave.open(str(output), "wb") as dst:
        dst.setparams((1, 2, rate, frames, "NONE", "not compressed"))
        for block in blocks:
            dst.writeframesraw(np.rint(block * gain).astype("<i2").tobytes())

    with wave.open(str(output), "rb") as audio:
        if (
            audio.getnchannels(),
            audio.getsampwidth(),
            audio.getframerate(),
            audio.getcomptype(),
        ) != (1, 2, rate, "NONE"):
            raise ToolError(
                "invalid_output", "The export is not the expected mono PCM WAV."
            )
        measured = 0
        for data in iter(lambda: audio.readframes(rate), b""):
            measured += len(data)
        if measured != frames * 2 or audio.getnframes() != frames:
            raise ToolError("invalid_output", "The exported WAV is incomplete.")
        return {
            "sample_rate_hz": audio.getframerate(),
            "channels": audio.getnchannels(),
            "samples_per_channel": audio.getnframes(),
            "duration_ms": frames * 1000 / rate,
        }


def narrate(source, output, arguments, context):
    text = read_script(source)
    voice = arguments.get("voice", models.DEFAULT_VOICE)
    pack = models.PACKS[models.NARRATION_MODEL]
    unavailable = ToolError(
        "dependency_unavailable",
        "The installed narration pack is missing or has changed.",
        f"Run a-toolbox models install {models.NARRATION_MODEL}.",
    )
    if not context.narration_model:
        raise unavailable
    try:
        with Path(context.narration_model).open("rb") as stream:
            if not models.matches_file(stream, pack):
                raise unavailable
            with zipfile.ZipFile(stream) as archive:
                engine = KokoroVoice(archive, voice)
    except OSError as exc:
        raise unavailable from exc
    props = write_wave(
        output, engine.synthesize(text), SAMPLE_RATE, context.max_output_bytes
    )
    props.update(
        voice=voice,
        language="en",
        model=models.NARRATION_MODEL,
        model_revision=models.NARRATION_REVISION,
        model_sha256=pack.sha256,
    )
    return Product(props, "ONNX Runtime", engine.version)
