"""Generate tests/fixtures/speech_gaps.wav: spoken phrases with exactly-known silence gaps.

Run once on macOS (uses `say`); the committed wav + json make the VAD test deterministic.
"""

import json
import subprocess
import tempfile
import wave
from pathlib import Path

SAMPLE_RATE = 16000
PHRASES = ["testing one two", "three four five", "six seven"]
GAPS_MS = [600, 400]  # exact silence inserted between phrases
EDGE_SILENCE_MS = 300  # leading/trailing silence around the whole file

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


TRIM_AMPLITUDE = 500  # ≈ -36 dBFS: anything quieter is leading/trailing silence


def synth_trimmed(text: str, tmp: Path) -> bytes:
    """Speak text, resample to 16 kHz mono, trim ONLY the outer silence. Returns PCM.

    Trimming happens in Python on first/last loud sample: ffmpeg's silenceremove can
    cut a phrase at its first internal quiet moment, which silently destroys fixtures.
    """
    aiff = tmp / "p.aiff"
    wav = tmp / "p.wav"
    subprocess.run(["say", "-o", str(aiff), text], check=True)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(aiff),
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(wav),
        ],
        check=True,
    )
    with wave.open(str(wav), "rb") as w:
        frames = w.readframes(w.getnframes())
    samples = memoryview(frames).cast("h")
    loud = [i for i, s in enumerate(samples) if abs(s) > TRIM_AMPLITUDE]
    if not loud:
        raise RuntimeError(f"synthesized clip for {text!r} is silent")
    return samples[loud[0] : loud[-1] + 1].tobytes()


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    silence = lambda ms: b"\x00\x00" * int(SAMPLE_RATE * ms / 1000)  # noqa: E731

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        clips = [synth_trimmed(p, tmp) for p in PHRASES]

    frames = silence(EDGE_SILENCE_MS)
    gaps = []  # (start_ms, end_ms) of each inserted inter-phrase gap
    for i, clip in enumerate(clips):
        frames += clip
        if i < len(GAPS_MS):
            start_ms = len(frames) // 2 * 1000 // SAMPLE_RATE
            frames += silence(GAPS_MS[i])
            gaps.append((start_ms, start_ms + GAPS_MS[i]))
    frames += silence(EDGE_SILENCE_MS)

    out = FIXTURES / "speech_gaps.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames)

    total_ms = len(frames) // 2 * 1000 // SAMPLE_RATE
    meta = {
        "sample_rate": SAMPLE_RATE,
        "total_ms": total_ms,
        "edge_silence_ms": EDGE_SILENCE_MS,
        "gaps_ms": gaps,
        "phrase_count": len(PHRASES),
    }
    (FIXTURES / "speech_gaps.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out} ({total_ms} ms), gaps at {gaps}")


if __name__ == "__main__":
    main()
