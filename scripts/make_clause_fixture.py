"""Generate tests/fixtures/clauses.wav: pauses at hand-labelled clause positions.

Spoken: "I like apples" | 600 ms | "because they are very" | 600 ms | "tasty indeed"
Pause 1 falls at the main/subordinate clause boundary (end-clause, native-like).
Pause 2 splits "very" from "tasty" inside the clause (mid-clause, breakdown).
"""

import json
import tempfile
import wave
from pathlib import Path

from make_vad_fixture import EDGE_SILENCE_MS, SAMPLE_RATE, synth_trimmed

PARTS = ["I like apples", "because they are very", "tasty indeed"]
PAUSE_MS = 600
EXPECTED = ["end_clause", "mid_clause"]
FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def main() -> None:
    silence = lambda ms: b"\x00\x00" * int(SAMPLE_RATE * ms / 1000)  # noqa: E731
    with tempfile.TemporaryDirectory() as td:
        clips = [synth_trimmed(p, Path(td)) for p in PARTS]

    frames = silence(EDGE_SILENCE_MS)
    gaps = []
    for i, clip in enumerate(clips):
        frames += clip
        if i < len(clips) - 1:
            start = len(frames) // 2 * 1000 // SAMPLE_RATE
            frames += silence(PAUSE_MS)
            gaps.append([start, start + PAUSE_MS])
    frames += silence(EDGE_SILENCE_MS)

    out = FIXTURES / "clauses.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames)
    meta = {
        "parts": PARTS,
        "gaps_ms": gaps,
        "expected_locations": EXPECTED,
        "total_ms": len(frames) // 2 * 1000 // SAMPLE_RATE,
    }
    (FIXTURES / "clauses.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out}: {meta}")


if __name__ == "__main__":
    main()
