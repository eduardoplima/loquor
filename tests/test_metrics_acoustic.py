"""Pure acoustic metrics over hand-constructed intervals — no audio involved."""

import pytest

from loquor.metrics.acoustic import pause_stats, pauses, phonation_time_ratio
from loquor.models import Interval


def speech(start: int, end: int) -> Interval:
    return Interval(kind="speech", start_ms=start, end_ms=end)


def silence(start: int, end: int) -> Interval:
    return Interval(kind="silence", start_ms=start, end_ms=end)


INTERVALS = [
    speech(0, 1000),
    silence(1000, 1150),  # 150 ms — below default 250 ms threshold
    speech(1150, 2000),
    silence(2000, 2600),  # 600 ms pause
    speech(2600, 3500),
    silence(3500, 4000),  # 500 ms pause
]


class TestPhonationTimeRatio:
    def test_ratio_of_speech_to_total(self) -> None:
        # speech: 1000 + 850 + 900 = 2750 of 4000 total
        assert phonation_time_ratio(INTERVALS, total_duration_ms=4000) == pytest.approx(0.6875)

    def test_no_speech_is_zero(self) -> None:
        assert phonation_time_ratio([silence(0, 1000)], total_duration_ms=1000) == 0.0

    def test_zero_duration_raises(self) -> None:
        with pytest.raises(ValueError):
            phonation_time_ratio([], total_duration_ms=0)


class TestPauses:
    def test_threshold_filters_short_silences(self) -> None:
        result = pauses(INTERVALS, threshold_ms=250)
        assert [(p.start_ms, p.end_ms) for p in result] == [(2000, 2600), (3500, 4000)]

    def test_lower_threshold_recovers_short_silences(self) -> None:
        # The stored floor is below any usable threshold: re-thresholding is a filter.
        assert len(pauses(INTERVALS, threshold_ms=100)) == 3

    def test_exact_threshold_included(self) -> None:
        assert len(pauses(INTERVALS, threshold_ms=500)) == 2

    def test_speech_never_returned(self) -> None:
        assert all(p.kind == "silence" for p in pauses(INTERVALS, threshold_ms=0))


class TestPauseStats:
    def test_stats_over_threshold(self) -> None:
        stats = pause_stats(INTERVALS, threshold_ms=250, total_duration_ms=4000)
        assert stats.count == 2
        assert stats.total_ms == 1100
        assert stats.mean_ms == pytest.approx(550)
        assert stats.max_ms == 600
        assert stats.per_minute == pytest.approx(30.0)  # 2 pauses in 4 s

    def test_no_pauses(self) -> None:
        stats = pause_stats([speech(0, 1000)], threshold_ms=250, total_duration_ms=1000)
        assert stats.count == 0
        assert stats.mean_ms is None
        assert stats.max_ms is None

    def test_histogram_bins(self) -> None:
        stats = pause_stats(INTERVALS, threshold_ms=250, total_duration_ms=4000)
        # default bins: 250-500, 500-1000, 1000-2000, 2000+
        assert [(b.lo_ms, b.hi_ms, b.count) for b in stats.histogram] == [
            (250, 500, 0),
            (500, 1000, 2),
            (1000, 2000, 0),
            (2000, None, 0),
        ]


class TestAcousticArticulationRate:
    def test_nuclei_per_second_of_phonation(self) -> None:
        from loquor.metrics.acoustic import acoustic_articulation_rate

        # 2750 ms phonation in INTERVALS; 11 nuclei -> 4.0 syll/s
        rate = acoustic_articulation_rate(nuclei_count=11, intervals=INTERVALS)
        assert rate == pytest.approx(4.0)

    def test_no_phonation_returns_none(self) -> None:
        from loquor.metrics.acoustic import acoustic_articulation_rate

        assert acoustic_articulation_rate(5, [silence(0, 1000)]) is None
