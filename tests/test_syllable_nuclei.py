"""Acoustic syllable nuclei on the speech fixture.

The fixture speaks "testing one two", "three four five", "six seven" — 10 syllables.
Nuclei detection legitimately misses unstressed syllables, so bounds are loose but
still tight enough to catch a broken port (0, or peaks-per-frame explosions).
"""

import json
from pathlib import Path

from loquor.audio.syllable_nuclei import detect_syllable_nuclei

FIXTURES = Path(__file__).parent / "fixtures"


def test_nucleus_count_close_to_spoken_syllables() -> None:
    nuclei_ms = detect_syllable_nuclei(FIXTURES / "speech_gaps.wav")
    assert 7 <= len(nuclei_ms) <= 13


def test_nuclei_fall_outside_inserted_gaps() -> None:
    meta = json.loads((FIXTURES / "speech_gaps.json").read_text())
    nuclei_ms = detect_syllable_nuclei(FIXTURES / "speech_gaps.wav")
    for t in nuclei_ms:
        for gap_start, gap_end in meta["gaps_ms"]:
            assert not (gap_start + 50 < t < gap_end - 50), f"nucleus at {t} inside gap"


def test_nuclei_sorted_and_within_recording() -> None:
    meta = json.loads((FIXTURES / "speech_gaps.json").read_text())
    nuclei_ms = detect_syllable_nuclei(FIXTURES / "speech_gaps.wav")
    assert nuclei_ms == sorted(nuclei_ms)
    assert all(0 <= t <= meta["total_ms"] for t in nuclei_ms)


def test_flat_tone_yields_no_nuclei_and_no_warnings(tmp_path: Path) -> None:
    """Degenerate audio (near-constant intensity) must return [] without Praat warnings."""
    import math
    import struct
    import warnings
    import wave

    tone = tmp_path / "tone.wav"
    with wave.open(str(tone), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(
            b"".join(
                struct.pack("<h", int(15000 * math.sin(2 * math.pi * 220 * i / 16000)))
                for i in range(16000)
            )
        )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert detect_syllable_nuclei(tone) == []
