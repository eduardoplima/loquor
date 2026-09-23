"""Utterance-fluency speed metrics — Mode B and dialogue ONLY (see the non-conflation rule).

These proxy the cognitive cost of formulating language; computing them on read-aloud
audio would produce numbers that look like progress and track nothing. Pure functions.
"""

from dataclasses import dataclass

from loquor.models import Interval


@dataclass(frozen=True)
class TimedWord:
    text: str
    start_ms: int | None
    end_ms: int | None
    syllables: int


def speech_rate(total_syllables: int, total_duration_ms: int) -> float:
    """Syllables per second of total time (pauses included)."""
    if total_duration_ms <= 0:
        raise ValueError("total_duration_ms must be positive")
    return total_syllables * 1000 / total_duration_ms


def text_articulation_rate(total_syllables: int, intervals: list[Interval]) -> float | None:
    """Syllables per second of phonation, from text-derived syllable counts."""
    phonation_ms = sum(i.duration_ms for i in intervals if i.kind == "speech")
    if phonation_ms == 0:
        return None
    return total_syllables * 1000 / phonation_ms


def run_lengths(words: list[TimedWord], pauses: list[Interval]) -> list[int]:
    """Syllables per run, where runs are word sequences between pauses.

    A pause splits two consecutive words when it lies between the end of one and the
    start of the next. Words without timings cannot be split from their neighbours and
    stay in the current run.
    """
    if not words:
        return []
    runs: list[int] = [0]
    prev_end: int | None = None
    for word in words:
        if prev_end is not None and word.start_ms is not None:
            split = any(
                p.start_ms >= prev_end - 50 and p.end_ms <= word.start_ms + 50
                for p in pauses
            )
            if split and runs[-1] > 0:
                runs.append(0)
        runs[-1] += word.syllables
        if word.end_ms is not None:
            prev_end = word.end_ms
    return runs


def mean_length_of_run(words: list[TimedWord], pauses: list[Interval]) -> float | None:
    """Mean syllables per run. None when there are no words."""
    runs = run_lengths(words, pauses)
    return sum(runs) / len(runs) if runs else None
