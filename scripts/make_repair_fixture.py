"""Generate tests/fixtures/repair.wav: spontaneous speech with scripted disfluencies.

Spoken (via `say`): "I I like, um, apples because, uh, they are, they are tasty"
-> repetitions: "I I" and "they are they are"; fillers: um, uh.
False starts (mid-word cutoffs) cannot be synthesized with `say`; that metric is
covered by unit tests and stays flagged low-confidence.
"""

import json
import tempfile
import wave
from pathlib import Path

from make_vad_fixture import EDGE_SILENCE_MS, SAMPLE_RATE, synth_trimmed

SPOKEN = "I I like, um, apples because, uh, they are, they are tasty"
FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def main() -> None:
    silence = b"\x00\x00" * int(SAMPLE_RATE * EDGE_SILENCE_MS / 1000)
    with tempfile.TemporaryDirectory() as td:
        clip = synth_trimmed(SPOKEN, Path(td))
    frames = silence + clip + silence

    out = FIXTURES / "repair.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(frames)
    meta = {
        "spoken": SPOKEN,
        "expected_fillers": 2,
        "expected_repetitions": 2,
        "total_ms": len(frames) // 2 * 1000 // SAMPLE_RATE,
    }
    (FIXTURES / "repair.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out}: {meta}")


if __name__ == "__main__":
    main()
