"""Generate tests/fixtures/reading.wav: a deliberately flawed read-aloud recording.

Reference: "the quick brown fox jumps over the lazy dog"
Spoken:    "the quick fox jumps over" [700 ms hesitation] "the very lazy dog"
           -> 'brown' skipped, 'very' inserted, one mid-reading pause.
"""

import json
import tempfile
import wave
from pathlib import Path

from make_vad_fixture import EDGE_SILENCE_MS, SAMPLE_RATE, synth_trimmed

REFERENCE = "the quick brown fox jumps over the lazy dog"
SPOKEN_PARTS = ["the quick fox jumps over", "the very lazy dog"]
HESITATION_MS = 700

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def main() -> None:
    silence = lambda ms: b"\x00\x00" * int(SAMPLE_RATE * ms / 1000)  # noqa: E731
    with tempfile.TemporaryDirectory() as td:
        clips = [synth_trimmed(p, Path(td)) for p in SPOKEN_PARTS]

    frames = silence(EDGE_SILENCE_MS) + clips[0]
    gap_start = len(frames) // 2 * 1000 // SAMPLE_RATE
    frames += silence(HESITATION_MS) + clips[1] + silence(EDGE_SILENCE_MS)

    out = FIXTURES / "reading.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames)

    meta = {
        "reference": REFERENCE,
        "skipped": "brown",
        "inserted": "very",
        "hesitation_ms": [gap_start, gap_start + HESITATION_MS],
        "total_ms": len(frames) // 2 * 1000 // SAMPLE_RATE,
    }
    (FIXTURES / "reading.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out}: {meta}")


if __name__ == "__main__":
    main()
