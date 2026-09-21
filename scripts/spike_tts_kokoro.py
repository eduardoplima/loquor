"""G2 spike: measure Kokoro-82M synthesis speed and write listening samples.

Throwaway measurement script; no production code imports it. Run it in an environment
that has `kokoro` and `soundfile` installed:

    python scripts/spike_tts_kokoro.py OUT_DIR [--device cpu|mps]

API verified against kokoro 0.9.4 with inspect: KPipeline(lang_code, repo_id, device),
pipeline(text, voice=, speed=) yields results whose .audio is a 24 kHz float tensor.
"""

import argparse
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro import KPipeline

REPO = "hexgrad/Kokoro-82M"
SAMPLE_RATE = 24_000

LINE_15 = (
    "The innkeeper wipes the counter, looks up at you, and asks what brings a stranger "
    "here tonight."
)
LINE_45 = (
    "Rain hammers the tin roof of the harbour office. Behind the desk, a tired clerk "
    "shuffles a stack of permits without looking at you. A ship's bell rings twice "
    "outside. She finally sighs, sets down her pen, and asks whether you have the "
    "captain's letter or not."
)
LINE_FR = (
    "La pluie frappe le toit du bureau du port. L'employée pose enfin son stylo et vous "
    "demande si vous avez la lettre du capitaine."
)

# One candidate per voice slot, for listening. Names listed from the hub, not from memory.
ENGLISH_VOICES = {
    "narrator": "bm_george",
    "female_1": "af_heart",
    "male_1": "am_michael",
    "male_2": "bm_fable",
    "female_2": "bf_emma",
}


def synth(pipeline: KPipeline, text: str, voice: str) -> tuple[np.ndarray, float]:
    start = time.perf_counter()
    chunks = [result.audio.cpu().numpy() for result in pipeline(text, voice=voice, speed=1)]
    elapsed = time.perf_counter() - start
    return np.concatenate(chunks), elapsed


def report(label: str, audio: np.ndarray, elapsed: float) -> None:
    seconds = len(audio) / SAMPLE_RATE
    rtf = elapsed / seconds
    print(f"{label:<34} {elapsed:6.2f} s synth  {seconds:5.1f} s audio  RTF {rtf:.3f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    start = time.perf_counter()
    english = KPipeline(lang_code="a", repo_id=REPO, device=args.device)
    print(f"load english pipeline ({args.device}): {time.perf_counter() - start:.2f} s")

    audio, elapsed = synth(english, LINE_15, ENGLISH_VOICES["narrator"])
    report("cold  15 words  narrator", audio, elapsed)
    for words, line in (("15", LINE_15), ("45", LINE_45)):
        audio, elapsed = synth(english, line, ENGLISH_VOICES["narrator"])
        report(f"warm  {words} words  narrator", audio, elapsed)

    for slot, voice in ENGLISH_VOICES.items():
        audio, elapsed = synth(english, LINE_15, voice)
        report(f"warm  15 words  {slot}={voice}", audio, elapsed)
        sf.write(args.out_dir / f"en_{slot}_{voice}.wav", audio, SAMPLE_RATE, subtype="PCM_16")

    # British voices are trained for lang_code 'b'; sample the narrator through it as well.
    british = KPipeline(lang_code="b", repo_id=REPO, model=english.model, device=args.device)
    audio, elapsed = synth(british, LINE_45, "bm_george")
    report("warm  45 words  bm_george via 'b'", audio, elapsed)
    sf.write(args.out_dir / "en_narrator_bm_george_british_g2p.wav", audio, SAMPLE_RATE,
             subtype="PCM_16")

    french = KPipeline(lang_code="f", repo_id=REPO, model=english.model, device=args.device)
    audio, elapsed = synth(french, LINE_FR, "ff_siwis")
    report("warm  fr        ff_siwis", audio, elapsed)
    sf.write(args.out_dir / "fr_ff_siwis.wav", audio, SAMPLE_RATE, subtype="PCM_16")


if __name__ == "__main__":
    main()
