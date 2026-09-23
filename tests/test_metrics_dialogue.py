"""Dialogue metrics: pooled over a whole game session, never averaged per turn."""

import pytest

from loquor.metrics.acoustic import speaking_window_ms, trim_edge_silence
from loquor.metrics.dialogue import (
    LOW_DATA_MIN_SYLLABLES,
    LOW_DATA_MIN_WINDOW_MS,
    SHORT_TURN_SYLLABLES,
    TurnData,
    TurnWord,
    pooled_metrics,
    response_latencies,
)
from loquor.metrics.fluency import run_lengths
from loquor.models import Interval


def sp(a: int, b: int) -> Interval:
    return Interval("speech", a, b)


def si(a: int, b: int) -> Interval:
    return Interval("silence", a, b)


def words(*spec: tuple[str, int, int, int]) -> list[TurnWord]:
    return [TurnWord(t, s, e, n) for t, s, e, n in spec]


def turn(
    intervals: list[Interval],
    ws: list[TurnWord],
    nuclei: int = 0,
    gap: int | None = 500,
    replays: int = 0,
    boundaries: set[int] | None = None,
) -> TurnData:
    return TurnData(
        intervals=intervals, words=ws, nuclei_count=nuclei, pre_record_gap_ms=gap,
        replay_count=replays, boundary_gaps=boundaries if boundaries is not None else set(),
    )


# --- acoustic helpers ----------------------------------------------------------------------


def test_trim_edge_silence_drops_leading_and_trailing_silence_only() -> None:
    iv = [si(0, 400), sp(400, 1000), si(1000, 1300), sp(1300, 2000), si(2000, 2600)]
    assert trim_edge_silence(iv) == iv[1:4]
    assert trim_edge_silence([sp(0, 500)]) == [sp(0, 500)]
    assert trim_edge_silence([si(0, 500)]) == []
    assert trim_edge_silence([]) == []


def test_speaking_window_is_first_speech_to_last_speech() -> None:
    iv = [si(0, 400), sp(400, 1000), si(1000, 1300), sp(1300, 2000), si(2000, 2600)]
    assert speaking_window_ms(iv) == 1600
    assert speaking_window_ms([si(0, 500)]) == 0


def test_run_lengths_split_on_pauses_between_timed_words() -> None:
    from loquor.metrics.fluency import TimedWord, mean_length_of_run

    ws = [TimedWord("so", 0, 200, 1), TimedWord("i", 250, 300, 1), TimedWord("think", 900, 1200, 1),
          TimedWord("yes", 1250, 1500, 1)]
    ps = [si(300, 900)]
    assert run_lengths(ws, ps) == [2, 2]
    assert mean_length_of_run(ws, ps) == 2.0
    assert run_lengths([], ps) == []


# --- pooling -------------------------------------------------------------------------------


def _two_turns() -> list[TurnData]:
    # turn A: 2 s window, 1.5 s phonation, 6 syllables, one 500 ms mid-clause pause
    a = turn(
        [si(0, 300), sp(300, 1300), si(1300, 1800), sp(1800, 2300), si(2300, 2600)],
        words(("i", 300, 500, 1), ("need", 550, 900, 1), ("a", 950, 1000, 1),
              ("stamp", 1050, 1300, 1), ("tonight", 1800, 2300, 2)),
        nuclei=7, gap=800,
    )
    # turn B: 1 s window, 1 s phonation, 2 syllables, no pause, ends a clause
    b = turn([si(0, 200), sp(200, 1200), si(1200, 1500)],
             words(("yes", 200, 700, 1), ("please", 750, 1200, 1)), nuclei=2, gap=300)
    return [a, b]


def test_rates_are_pooled_sums_not_averages_of_turn_rates() -> None:
    m = pooled_metrics(_two_turns(), threshold_ms=250)
    # speech rate: (6+2) syllables over (2000+1000) ms of window
    assert m.speech_rate == pytest.approx(8 * 1000 / 3000)
    # per-turn rates would be 3.0 and 2.0, whose mean 2.5 differs from the pooled 2.667
    assert m.speech_rate != pytest.approx(2.5)
    assert m.articulation_rate_text == pytest.approx(8 * 1000 / 2500)
    assert m.articulation_rate_acoustic == pytest.approx(9 * 1000 / 2500)
    assert m.phonation_time_ratio == pytest.approx(2500 / 3000)
    assert m.total_window_ms == 3000 and m.total_syllables == 8 and m.turn_count == 2


def test_edge_silence_never_counts_as_a_pause() -> None:
    m = pooled_metrics(_two_turns(), threshold_ms=250)
    assert m.pause_count == 1  # only the 500 ms silence inside turn A
    assert m.mean_pause_ms == 500
    assert m.pauses_per_minute == pytest.approx(1 / (3000 / 60_000))


def test_pause_locations_are_summed_per_kind_and_never_merged() -> None:
    turns = _two_turns()
    m = pooled_metrics(turns, threshold_ms=250)
    assert (m.mid_clause_pauses, m.end_clause_pauses) == (1, 0)
    turns[0] = TurnData(**{**turns[0].__dict__, "boundary_gaps": {3}})  # after "stamp"
    m = pooled_metrics(turns, threshold_ms=250)
    assert (m.mid_clause_pauses, m.end_clause_pauses) == (0, 1)
    assert m.end_clause_pauses_per_minute == pytest.approx(1 / (3000 / 60_000))


def test_the_threshold_is_a_filter_over_the_same_rows() -> None:
    assert pooled_metrics(_two_turns(), threshold_ms=600).pause_count == 0


def test_mean_length_of_run_pools_runs_and_a_turn_boundary_ends_a_run() -> None:
    m = pooled_metrics(_two_turns(), threshold_ms=250)
    # turn A runs: [4 syllables, 2 syllables]; turn B is short and excluded from MLR
    assert m.mean_length_of_run == pytest.approx(3.0)
    assert m.short_turn_count == 1


def test_short_turns_still_count_in_the_pooled_rates() -> None:
    m = pooled_metrics(_two_turns(), threshold_ms=250)
    assert m.total_syllables == 8  # turn B's 2 syllables are in
    assert SHORT_TURN_SYLLABLES == 5


def test_repair_counts_are_per_turn_and_transcripts_never_join() -> None:
    a = turn([sp(0, 1000)], words(("yes", 0, 400, 1), ("yes", 500, 1000, 1)))
    b = turn([sp(0, 1000)], words(("yes", 0, 400, 1), ("[UM]", 500, 700, 1), ("no", 750, 1000, 1)))
    m = pooled_metrics([a, b], threshold_ms=250)
    assert m.repetitions == 1  # "yes yes" inside a, not "yes | yes" across a and b
    assert m.filled_pauses == 1


def test_low_data_is_flagged_and_metrics_still_computed() -> None:
    m = pooled_metrics(_two_turns(), threshold_ms=250)
    assert m.low_data is True and m.speech_rate is not None
    assert LOW_DATA_MIN_WINDOW_MS == 30_000 and LOW_DATA_MIN_SYLLABLES == 60


def test_no_speech_at_all_gives_none_rates_not_errors() -> None:
    m = pooled_metrics([turn([si(0, 800)], [])], threshold_ms=250)
    assert m.speech_rate is None and m.articulation_rate_text is None
    assert m.mean_length_of_run is None and m.pause_count == 0
    assert pooled_metrics([], threshold_ms=250).turn_count == 0


def test_syllable_fallback_rate_is_surfaced() -> None:
    a = turn([sp(0, 1000)], [TurnWord("hello", 0, 400, 2, "cmudict"),
                             TurnWord("zorbl", 500, 1000, 2, "rule")])
    assert pooled_metrics([a], threshold_ms=250).syllable_fallback_rate == 0.5


# --- response latency ----------------------------------------------------------------------


def test_latency_is_the_client_gap_plus_the_acoustic_onset() -> None:
    a, b = _two_turns()
    lat = response_latencies([a, b])
    assert [x.latency_ms for x in lat] == [800 + 300, 300 + 200]
    assert all(not x.flags for x in lat)


def test_latency_flags_replays_missing_gaps_and_early_speech() -> None:
    replayed = turn([si(0, 300), sp(300, 800)], words(("hi", 300, 800, 1)), gap=400, replays=2)
    no_gap = turn([si(0, 300), sp(300, 800)], words(("hi", 300, 800, 1)), gap=None)
    early = turn([sp(20, 800)], words(("hi", 20, 800, 1)), gap=400)
    lat = response_latencies([replayed, no_gap, early])
    assert lat[0].flags == ("replayed",) and lat[0].latency_ms == 700
    assert lat[1].flags == ("missing_client_gap",) and lat[1].latency_ms is None
    assert lat[2].flags == ("speech_at_start",) and lat[2].latency_ms == 420


def test_latency_summary_uses_unflagged_turns_only() -> None:
    clean = turn([si(0, 300), sp(300, 800)], words(("hi", 300, 800, 1)), gap=500)
    other = turn([si(0, 700), sp(700, 900)], words(("hi", 700, 900, 1)), gap=500)
    flagged = turn([si(0, 300), sp(300, 800)], words(("hi", 300, 800, 1)), gap=9000, replays=1)
    m = pooled_metrics([clean, other, flagged], threshold_ms=250)
    assert m.latency.median_ms == 1000 and m.latency.mean_ms == 1000
    assert m.latency.measured == 2 and m.latency.flagged == 1
    assert "tap" in m.latency.caveat.lower()
