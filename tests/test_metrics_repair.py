"""Repair metrics (Mode B only): filled pauses, repetitions, false starts. Pure."""

import pytest

from loquor.metrics.repair import (
    false_start_count,
    filled_pause_indices,
    repetition_count,
    unaligned_phonation,
)
from loquor.models import Interval


class TestFilledPauses:
    def test_bracketed_crisperwhisper_tokens(self) -> None:
        words = ["I", "[UM]", "like", "[UH]", "it"]
        assert filled_pause_indices(words) == [1, 3]

    def test_plain_fillers(self) -> None:
        assert filled_pause_indices(["um,", "well", "Uh", "yes"]) == [0, 2]

    def test_no_fillers(self) -> None:
        assert filled_pause_indices(["nothing", "here"]) == []


class TestRepetitionCount:
    def test_single_word_repeat(self) -> None:
        assert repetition_count(["I", "I", "like", "it"]) == 1

    def test_phrase_repeat(self) -> None:
        assert repetition_count(["they", "are", "they", "are", "tasty"]) == 1

    def test_repeat_across_filler_still_counts(self) -> None:
        assert repetition_count(["I", "[UM]", "I", "like"]) == 1

    def test_triple_repeat_counts_twice(self) -> None:
        assert repetition_count(["no", "no", "no"]) == 2

    def test_case_and_punctuation_ignored(self) -> None:
        assert repetition_count(["They", "are,", "they", "are"]) == 1

    def test_clean_speech(self) -> None:
        assert repetition_count(["the", "cat", "sat", "down"]) == 0


class TestFalseStartCount:
    def test_cutoff_marked_words(self) -> None:
        # verbatim ASR marks abandoned words with a trailing hyphen
        assert false_start_count(["I", "wan-", "I", "need", "it"]) == 1

    def test_no_cutoffs(self) -> None:
        assert false_start_count(["all", "good", "here"]) == 0


class TestUnalignedPhonation:
    def test_speech_not_covered_by_words_is_flagged(self) -> None:
        intervals = [
            Interval(kind="speech", start_ms=0, end_ms=1000),
            Interval(kind="silence", start_ms=1000, end_ms=1500),
            Interval(kind="speech", start_ms=1500, end_ms=2000),
        ]
        # words cover 0-400 and 1500-2000; 400-1000 is phonation with no word: a
        # candidate filled pause the ASR may have dropped
        spans = [(0, 400), (1500, 2000)]
        result = unaligned_phonation(intervals, spans, min_ms=150)
        assert result == [Interval(kind="speech", start_ms=400, end_ms=1000)]

    def test_short_gaps_ignored(self) -> None:
        intervals = [Interval(kind="speech", start_ms=0, end_ms=500)]
        spans = [(0, 200), (300, 500)]  # 100 ms uncovered
        assert unaligned_phonation(intervals, spans, min_ms=150) == []

    def test_fully_covered_speech_yields_nothing(self) -> None:
        intervals = [Interval(kind="speech", start_ms=0, end_ms=500)]
        assert unaligned_phonation(intervals, [(0, 500)], min_ms=150) == []

    def test_no_words_all_speech_is_unaligned(self) -> None:
        intervals = [Interval(kind="speech", start_ms=100, end_ms=600)]
        result = unaligned_phonation(intervals, [], min_ms=150)
        assert result == [Interval(kind="speech", start_ms=100, end_ms=600)]


def test_rates_are_left_to_caller() -> None:
    # counts are pure; per-minute normalization happens at the API with duration
    assert repetition_count([]) == 0
    with pytest.raises(ValueError):
        unaligned_phonation([], [], min_ms=0)
