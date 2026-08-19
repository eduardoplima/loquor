"""Utterance-fluency speed metrics (Mode B only). Pure functions."""

import pytest

from loquor.metrics.fluency import (
    TimedWord,
    mean_length_of_run,
    speech_rate,
    text_articulation_rate,
)
from loquor.models import Interval


def silence(start: int, end: int) -> Interval:
    return Interval(kind="silence", start_ms=start, end_ms=end)


def speech(start: int, end: int) -> Interval:
    return Interval(kind="speech", start_ms=start, end_ms=end)


class TestSpeechRate:
    def test_syllables_per_second_of_total_time(self) -> None:
        assert speech_rate(total_syllables=12, total_duration_ms=6000) == pytest.approx(2.0)

    def test_zero_duration_raises(self) -> None:
        with pytest.raises(ValueError):
            speech_rate(5, 0)


class TestTextArticulationRate:
    def test_syllables_per_second_of_phonation(self) -> None:
        intervals = [speech(0, 2000), silence(2000, 3000), speech(3000, 5000)]
        assert text_articulation_rate(12, intervals) == pytest.approx(3.0)

    def test_none_when_no_phonation(self) -> None:
        assert text_articulation_rate(5, [silence(0, 1000)]) is None


class TestMeanLengthOfRun:
    def test_words_split_into_runs_by_pauses(self) -> None:
        # run 1: 2+1 syllables, run 2: 3+2 -> MLR = 4.0
        words = [
            TimedWord("apple", 0, 400, 2),
            TimedWord("pie", 450, 700, 1),
            TimedWord("umbrella", 1500, 2100, 3),
            TimedWord("berry", 2150, 2500, 2),
        ]
        pauses = [silence(700, 1500)]
        assert mean_length_of_run(words, pauses) == pytest.approx(4.0)

    def test_no_pauses_is_one_run(self) -> None:
        words = [TimedWord("a", 0, 100, 1), TimedWord("b", 150, 250, 1)]
        assert mean_length_of_run(words, []) == pytest.approx(2.0)

    def test_pause_not_between_words_does_not_split(self) -> None:
        # trailing pause after the last word: still a single run
        words = [TimedWord("a", 0, 100, 1), TimedWord("b", 150, 250, 1)]
        pauses = [silence(300, 900)]
        assert mean_length_of_run(words, pauses) == pytest.approx(2.0)

    def test_no_words_is_none(self) -> None:
        assert mean_length_of_run([], []) is None

    def test_word_without_timing_joins_current_run(self) -> None:
        words = [
            TimedWord("a", 0, 100, 1),
            TimedWord("x", None, None, 2),
            TimedWord("b", 150, 250, 1),
        ]
        assert mean_length_of_run(words, []) == pytest.approx(4.0)
