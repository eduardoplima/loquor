"""Pure cadence metrics for a rehearsal: per slide, checkpoint table and pooled totals.

Rehearsal speech is a rehearsed script, not formulation, so Mode B pause location does not appear
here: timing against the plan, speaking rate and pause counts. The acoustic speed set (speech
rate, articulation rate, mean length of run) is counted in syllable nuclei, never in ASR words or
text syllables; it stays on the rehearsal's own axis.
Aggregates are ratios of sums, never means of per-slide ratios."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from loquor.asr import TranscriptWord
from loquor.metrics.acoustic import (
    DEFAULT_HISTOGRAM_EDGES_MS,
    HistogramBin,
    PauseStats,
    acoustic_articulation_rate,
    pause_stats,
    pauses,
    speaking_window_ms,
    trim_edge_silence,
)
from loquor.models import Interval
from loquor.rehearsal.profile import PORTUGUESE
from loquor.rehearsal.script import Script, ScriptSlide

SKIPPED_MAX_MS = 2000
LONG_PAUSE_MS = 2000
# The default (Portuguese) profile's; other languages pass their own to `totals`.
CRUTCH_WORDS = PORTUGUESE.crutch_words
CRUTCH_CAVEAT = PORTUGUESE.crutch_caveat
CALIBRATION_WPM = 120
_PUNCT = ".,;:!?\"'()[]«»…"


@dataclass(frozen=True)
class SlidePart:
    duration_ms: int
    intervals: list[Interval]
    words: list[TranscriptWord]
    nuclei_ms: list[int]
    analysed: bool


@dataclass(frozen=True)
class SlideMetrics:
    n: int
    target_s: int
    actual_s: float
    delta_s: float
    words_scripted: int
    words_spoken: int
    wpm_total: float | None
    wpm_speaking: float | None
    spoken_ratio: float | None
    phonation_ratio: float | None
    articulation_nuclei_per_s: float | None
    pauses: PauseStats
    long_pauses: list[Interval]
    leading_silence_ms: int
    trailing_silence_ms: int
    skipped: bool  # recorded, under SKIPPED_MAX_MS in all, and no speech: passed over
    analysed: bool
    recorded: bool  # False when the slide has no part at all (never reached, or lost)
    speech_ms: int = 0
    window_ms: int = 0  # summed trimmed speaking window, the denominator of pauses.per_minute
    speech_rate_nuclei_per_s: float | None = None
    mean_run_nuclei: float | None = None
    runs: int = 0
    nuclei: int = 0


@dataclass(frozen=True)
class CheckpointRow:
    slide_n: int
    planned_s: int
    actual_s: float
    delta_s: float


@dataclass(frozen=True)
class Totals:
    target_s: int
    actual_s: float
    delta_s: float
    words_scripted: int
    words_spoken: int
    wpm_total: float | None
    phonation_ratio: float | None
    pauses: PauseStats
    crutch_words: dict[str, int]
    crutch_caveat: str
    speech_rate_nuclei_per_s: float | None = None
    mean_run_nuclei: float | None = None
    runs: int = 0


def _empty_pause_stats() -> PauseStats:
    return merge_pause_stats([], 0)


def merge_pause_stats(parts: list[PauseStats], window_ms: int) -> PauseStats:
    """Pool pause stats: sum counts, totals and histogram bins; rate over the summed window."""
    count = sum(p.count for p in parts)
    total = sum(p.total_ms for p in parts)
    maxes = [p.max_ms for p in parts if p.max_ms is not None]
    if parts:
        histogram = [
            HistogramBin(b.lo_ms, b.hi_ms, sum(p.histogram[i].count for p in parts))
            for i, b in enumerate(parts[0].histogram)
        ]
    else:
        edges = DEFAULT_HISTOGRAM_EDGES_MS
        his = [*edges[1:], None]
        histogram = [HistogramBin(lo, hi, 0) for lo, hi in zip(edges, his, strict=True)]
    return PauseStats(
        count=count,
        total_ms=total,
        mean_ms=total / count if count else None,
        max_ms=max(maxes) if maxes else None,
        per_minute=count / (window_ms / 60_000) if window_ms > 0 else 0.0,
        histogram=histogram,
    )


def nuclei_runs(nuclei_ms: list[int], pauses: list[Interval]) -> list[int]:
    """Nuclei per run: runs are split at each pause's end. A nucleus inside a pause stays in the
    run before it. Runs with no nuclei are dropped."""
    ends = [p.end_ms for p in sorted(pauses, key=lambda p: p.start_ms)]
    counts = [0] * (len(ends) + 1)
    for t in sorted(nuclei_ms):
        counts[sum(1 for e in ends if t >= e)] += 1
    return [c for c in counts if c > 0]


def slide_metrics(slide: ScriptSlide, parts: list[SlidePart], threshold_ms: int) -> SlideMetrics:
    duration_ms = sum(p.duration_ms for p in parts)
    actual_s = duration_ms / 1000
    analysed = bool(parts) and all(p.analysed for p in parts)
    all_intervals = [i for p in parts for i in p.intervals]
    speech_ms = sum(i.duration_ms for i in all_intervals if i.kind == "speech")

    trimmed = [trim_edge_silence(p.intervals) for p in parts]
    window_ms = sum(speaking_window_ms(t) for t in trimmed)
    merged = (
        merge_pause_stats(
            [pause_stats(t, threshold_ms, max(window_ms, 1)) for t in trimmed], window_ms
        )
        if parts
        else _empty_pause_stats()
    )

    long_pauses: list[Interval] = []
    offset = 0
    for part, t in zip(parts, trimmed, strict=True):
        for p in pauses(t, threshold_ms):
            if p.duration_ms >= LONG_PAUSE_MS:
                long_pauses.append(Interval(p.kind, p.start_ms + offset, p.end_ms + offset))
        offset += part.duration_ms

    leading = trailing = 0
    if parts:
        first, last = parts[0].intervals, parts[-1].intervals
        if first and first[0].kind == "silence":
            leading = first[0].duration_ms
        if last and last[-1].kind == "silence":
            trailing = last[-1].duration_ms

    words_scripted = slide.word_count
    words_spoken = sum(len(p.words) for p in parts) if analysed else 0
    wpm_total = wpm_speaking = spoken_ratio = articulation = None
    speech_rate = mean_run = None
    run_lengths: list[int] = []
    if analysed:
        if actual_s > 0:
            wpm_total = words_spoken / (actual_s / 60)
        if window_ms > 0:
            wpm_speaking = words_spoken / (window_ms / 60_000)
        if words_scripted > 0:
            spoken_ratio = words_spoken / words_scripted
        nuclei_total = sum(len(p.nuclei_ms) for p in parts)
        articulation = acoustic_articulation_rate(nuclei_total, all_intervals)
        for part, t in zip(parts, trimmed, strict=True):
            run_lengths += nuclei_runs(part.nuclei_ms, pauses(t, threshold_ms))
        if window_ms > 0:
            speech_rate = nuclei_total / (window_ms / 1000)
        if run_lengths:
            mean_run = sum(run_lengths) / len(run_lengths)

    return SlideMetrics(
        n=slide.n,
        target_s=slide.target_s,
        actual_s=actual_s,
        delta_s=actual_s - slide.target_s,
        words_scripted=words_scripted,
        words_spoken=words_spoken,
        wpm_total=wpm_total,
        wpm_speaking=wpm_speaking,
        spoken_ratio=spoken_ratio,
        phonation_ratio=speech_ms / duration_ms if duration_ms > 0 else None,
        articulation_nuclei_per_s=articulation,
        pauses=merged,
        long_pauses=long_pauses,
        leading_silence_ms=leading,
        trailing_silence_ms=trailing,
        skipped=bool(parts) and duration_ms < SKIPPED_MAX_MS and speech_ms == 0,
        analysed=analysed,
        recorded=bool(parts),
        speech_ms=speech_ms,
        window_ms=window_ms,
        speech_rate_nuclei_per_s=speech_rate,
        mean_run_nuclei=mean_run,
        runs=len(run_lengths),
        nuclei=sum(run_lengths) if analysed else 0,
    )


def checkpoint_rows(script: Script, slides: list[SlideMetrics]) -> list[CheckpointRow]:
    rows = []
    for cp in script.checkpoints:
        actual = sum(s.actual_s for s in slides if s.n < cp.slide_n)
        rows.append(CheckpointRow(cp.slide_n, cp.at_s, actual, actual - cp.at_s))
    return rows


def crutch_counts(words: list[str], crutch_words: Sequence[str] = CRUTCH_WORDS) -> dict[str, int]:
    """Whole-token matches, case and edge punctuation ignored ("[UM]" is "um"). No context:
    a crutch word that is also an ordinary word counts every time."""
    counts = dict.fromkeys(crutch_words, 0)
    for w in words:
        key = w.lower().strip(_PUNCT)
        if key in counts:
            counts[key] += 1
    return {k: v for k, v in counts.items() if v > 0}


def totals(
    script: Script,
    slides: list[SlideMetrics],
    threshold_ms: int,
    all_words: list[str],
    crutch_words: Sequence[str] = CRUTCH_WORDS,
    crutch_caveat: str = CRUTCH_CAVEAT,
) -> Totals:
    actual_s = sum(s.actual_s for s in slides)
    # Pooled wpm is a ratio of sums over one population: analysed slides' words over their time.
    analysed_s = sum(s.actual_s for s in slides if s.analysed)
    words_spoken = sum(s.words_spoken for s in slides)
    speech_ms = sum(s.speech_ms for s in slides)
    fluent = [s for s in slides if s.analysed]
    nuclei = sum(s.nuclei for s in fluent)
    runs = sum(s.runs for s in fluent)
    window_s = sum(s.window_ms for s in fluent) / 1000
    return Totals(
        target_s=script.total_target_s,
        actual_s=actual_s,
        delta_s=actual_s - script.total_target_s,
        words_scripted=sum(s.words_scripted for s in slides),
        words_spoken=words_spoken,
        wpm_total=words_spoken / (analysed_s / 60) if analysed_s > 0 else None,
        phonation_ratio=speech_ms / (actual_s * 1000) if actual_s > 0 else None,
        pauses=merge_pause_stats([s.pauses for s in slides], sum(s.window_ms for s in slides)),
        crutch_words=crutch_counts(all_words, crutch_words),
        crutch_caveat=crutch_caveat,
        speech_rate_nuclei_per_s=nuclei / window_s if window_s > 0 else None,
        mean_run_nuclei=nuclei / runs if runs else None,
        runs=runs,
    )
