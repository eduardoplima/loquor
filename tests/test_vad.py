"""Silence detection against a fixture with exactly-known inserted gaps.

Tolerance is bounded by Silero's 32 ms window resolution plus edge ambiguity of
synthesized speech onsets; ±150 ms is well inside what a 250 ms threshold needs.
"""

import json
from pathlib import Path

import pytest

from loquor.audio.vad import detect_intervals
from loquor.models import Interval

FIXTURES = Path(__file__).parent / "fixtures"
TOLERANCE_MS = 150


@pytest.fixture(scope="module")
def result() -> tuple[list[Interval], dict]:  # type: ignore[type-arg]
    meta = json.loads((FIXTURES / "speech_gaps.json").read_text())
    intervals = detect_intervals(FIXTURES / "speech_gaps.wav")
    return intervals, meta


def test_intervals_tile_the_recording(result: tuple[list[Interval], dict]) -> None:  # type: ignore[type-arg]
    intervals, meta = result
    assert intervals[0].start_ms == 0
    assert abs(intervals[-1].end_ms - meta["total_ms"]) <= 1
    for a, b in zip(intervals, intervals[1:], strict=False):
        assert a.end_ms == b.start_ms, "intervals must be contiguous"


def test_each_inserted_gap_is_detected(result: tuple[list[Interval], dict]) -> None:  # type: ignore[type-arg]
    intervals, meta = result
    silences = [i for i in intervals if i.kind == "silence"]
    for gap_start, gap_end in meta["gaps_ms"]:
        matching = [
            s
            for s in silences
            if s.start_ms <= (gap_start + gap_end) / 2 <= s.end_ms
        ]
        assert len(matching) == 1, f"gap {gap_start}-{gap_end} not found"
        s = matching[0]
        expected = gap_end - gap_start
        assert abs(s.duration_ms - expected) <= TOLERANCE_MS, (
            f"gap {gap_start}-{gap_end}: expected ~{expected} ms, got {s.duration_ms} ms"
        )


def test_edge_silences_detected(result: tuple[list[Interval], dict]) -> None:  # type: ignore[type-arg]
    intervals, _ = result
    assert intervals[0].kind == "silence"
    assert intervals[-1].kind == "silence"


def test_speech_detected_between_gaps(result: tuple[list[Interval], dict]) -> None:  # type: ignore[type-arg]
    intervals, meta = result
    speech = [i for i in intervals if i.kind == "speech"]
    assert len(speech) == meta["phrase_count"]
