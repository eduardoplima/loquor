import pytest

from loquor.asr import TranscriptWord
from loquor.models import Interval
from loquor.rehearsal.metrics import (
    SlidePart,
    checkpoint_rows,
    crutch_counts,
    nuclei_runs,
    slide_metrics,
    totals,
)
from loquor.rehearsal.script import Checkpoint, Script, ScriptSlide


def slide(n: int = 1, target_s: int = 50, words: int = 100) -> ScriptSlide:
    return ScriptSlide(n=n, title=f"S{n}", target_s=target_s, text="x", word_count=words)


def words(k: int) -> list[TranscriptWord]:
    return [TranscriptWord("w", i * 100, i * 100 + 50) for i in range(k)]


def part(
    duration_ms: int, intervals: list[Interval], k: int = 0, analysed: bool = True
) -> SlidePart:
    return SlidePart(duration_ms, intervals, words(k), [i * 100 for i in range(10)], analysed)


def S(a: int, b: int) -> Interval:
    return Interval("silence", a, b)


def P(a: int, b: int) -> Interval:
    return Interval("speech", a, b)


def test_actual_and_delta_against_target() -> None:
    m = slide_metrics(slide(target_s=50), [part(55_000, [P(0, 55_000)])], 250)
    assert m.actual_s == 55.0
    assert m.delta_s == 5.0


def test_wpm_total_uses_whole_slide_time() -> None:
    m = slide_metrics(
        slide(), [part(50_000, [S(0, 300), P(300, 49_000), S(49_000, 50_000)], 100)], 250
    )
    assert m.wpm_total == 120.0
    assert m.leading_silence_ms == 300
    assert m.trailing_silence_ms == 1000


def test_pause_stats_ignore_edge_silence_of_each_part() -> None:
    ivs = [S(0, 3000), P(3000, 5000), S(5000, 5600), P(5600, 8000), S(8000, 12_000)]
    m = slide_metrics(slide(), [part(12_000, ivs, 5), part(12_000, ivs, 5)], 250)
    assert m.pauses.count == 2
    assert m.pauses.total_ms == 1200
    assert m.long_pauses == []


def test_long_pauses_are_offset_by_earlier_parts() -> None:
    ivs = [P(0, 1000), S(1000, 4000), P(4000, 5000)]
    m = slide_metrics(slide(), [part(5000, ivs), part(5000, ivs)], 250)
    assert m.long_pauses == [Interval("silence", 1000, 4000), Interval("silence", 6000, 9000)]


def test_slide_under_two_seconds_without_speech_is_skipped() -> None:
    assert slide_metrics(slide(), [part(1500, [S(0, 1500)])], 250).skipped
    assert not slide_metrics(slide(), [part(1500, [P(0, 1500)])], 250).skipped


def test_slide_without_parts_is_unrecorded_not_skipped() -> None:
    m = slide_metrics(slide(target_s=30), [], 250)
    assert m.recorded is False
    assert m.skipped is False
    assert slide_metrics(slide(), [part(1500, [S(0, 1500)])], 250).recorded is True


def test_unanalysed_slide_has_no_word_metrics_but_has_time() -> None:
    m = slide_metrics(
        slide(), [part(10_000, [P(0, 8000), S(8000, 10_000)], 0, analysed=False)], 250
    )
    assert not m.analysed
    assert m.actual_s == 10.0
    assert m.wpm_total is None and m.wpm_speaking is None and m.spoken_ratio is None
    assert m.words_spoken == 0
    assert m.phonation_ratio == 0.8


def test_checkpoint_rows_accumulate_slides_before_the_divider() -> None:
    script = Script("t", [slide(1, 30), slide(2, 30)], [Checkpoint(2, 30), Checkpoint(3, 60)], 60)
    ms = [
        slide_metrics(slide(1, 30), [part(35_000, [P(0, 35_000)])], 250),
        slide_metrics(slide(2, 30), [part(20_000, [P(0, 20_000)])], 250),
    ]
    rows = checkpoint_rows(script, ms)
    assert [(r.slide_n, r.actual_s, r.delta_s) for r in rows] == [(2, 35.0, 5.0), (3, 55.0, -5.0)]


def test_totals_are_ratios_of_sums_not_means() -> None:
    script = Script("t", [slide(1, 10, 10), slide(2, 90, 90)], [], 100)
    a = slide_metrics(slide(1, 10, 10), [part(10_000, [P(0, 10_000)], 20)], 250)
    b = slide_metrics(
        slide(2, 90, 90),
        [part(90_000, [P(0, 30_000), S(30_000, 31_000), P(31_000, 40_000), S(40_000, 90_000)], 90)],
        250,
    )
    t = totals(script, [a, b], 250, ["Né", "né."])
    assert t.actual_s == 100.0
    assert t.wpm_total == 66.0  # 110 words / (100 s / 60), not mean(120, 60)
    assert t.phonation_ratio == (10_000 + 39_000) / 100_000
    assert t.pauses.count == 1
    assert t.crutch_words == {"né": 2}


def test_crutch_counts_normalise_case_and_punctuation() -> None:
    assert crutch_counts(["Né,", "então", "tipo", "TIPO", "casa"]) == {
        "né": 1,
        "então": 1,
        "tipo": 2,
    }


def test_totals_wpm_uses_analysed_slides_only() -> None:
    script = Script("t", [slide(1, 60, 60), slide(2, 60, 60)], [], 120)
    a = slide_metrics(slide(1, 60, 60), [part(60_000, [P(0, 60_000)], 60)], 250)
    b = slide_metrics(slide(2, 60, 60), [part(60_000, [P(0, 60_000)], 0, analysed=False)], 250)
    t = totals(script, [a, b], 250, [])
    assert t.actual_s == 120.0
    assert t.wpm_total == 60.0
    assert totals(script, [b], 250, []).wpm_total is None


def test_nuclei_runs_split_at_pauses() -> None:
    assert nuclei_runs([100, 200, 900, 1000, 1100], [S(300, 800)]) == [2, 3]
    assert nuclei_runs([100, 200], [S(300, 800)]) == [2]  # empty trailing run dropped
    assert nuclei_runs([], [S(300, 800)]) == []
    assert nuclei_runs([100, 500, 900], [S(300, 800)]) == [2, 1]  # inside a pause: run before


def _fluent_part(nuclei: list[int]) -> SlidePart:
    ivs = [S(0, 50), P(50, 300), S(300, 800), P(800, 1_200), S(1_200, 2_000)]
    return SlidePart(2_000, ivs, words(5), nuclei, True)


def test_speech_rate_and_mean_run_per_slide() -> None:
    m = slide_metrics(slide(), [_fluent_part([100, 200, 900, 1000, 1100])], 250)
    assert m.nuclei == 5 and m.runs == 2 and m.mean_run_nuclei == 2.5
    assert m.speech_rate_nuclei_per_s == pytest.approx(5 / 1.15)  # window 50..1200


def test_runs_do_not_span_parts() -> None:
    ivs = [P(0, 1000)]
    parts = [SlidePart(1000, ivs, words(1), [100, 200], True) for _ in range(2)]
    m = slide_metrics(slide(), parts, 250)
    assert m.runs == 2 and m.nuclei == 4 and m.mean_run_nuclei == 2.0


def test_totals_pool_runs_and_nuclei_as_ratios_of_sums() -> None:
    script = Script("t", [slide(1), slide(2)], [], 100)
    a = slide_metrics(slide(1), [_fluent_part([100, 200, 900, 1000, 1100])], 250)  # 5 / 2 runs
    ivs = [P(0, 1000)]
    b = slide_metrics(slide(2), [SlidePart(1000, ivs, words(1), [100], True)], 250)  # 1 / 1 run
    t = totals(script, [a, b], 250, [])
    assert t.runs == 3
    assert t.mean_run_nuclei == 2.0  # 6 / 3, not mean(2.5, 1)
    assert t.speech_rate_nuclei_per_s == pytest.approx(6 / 2.15)


def test_unanalysed_slide_has_null_fluency() -> None:
    p = SlidePart(2_000, [P(0, 2_000)], [], [100, 200], False)
    m = slide_metrics(slide(), [p], 250)
    assert m.speech_rate_nuclei_per_s is None and m.mean_run_nuclei is None
    assert m.runs == 0 and m.nuclei == 0
