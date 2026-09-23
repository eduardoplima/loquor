"""Pure acoustic metrics: given intervals, return numbers. No audio I/O here."""

from dataclasses import dataclass

from loquor.models import Interval

DEFAULT_HISTOGRAM_EDGES_MS = (250, 500, 1000, 2000)


@dataclass(frozen=True)
class HistogramBin:
    lo_ms: int
    hi_ms: int | None  # None = open-ended top bin
    count: int


@dataclass(frozen=True)
class PauseStats:
    count: int
    total_ms: int
    mean_ms: float | None
    max_ms: int | None
    per_minute: float
    histogram: list[HistogramBin]


def phonation_time_ratio(intervals: list[Interval], total_duration_ms: int) -> float:
    if total_duration_ms <= 0:
        raise ValueError("total_duration_ms must be positive")
    speech_ms = sum(i.duration_ms for i in intervals if i.kind == "speech")
    return speech_ms / total_duration_ms


def acoustic_articulation_rate(nuclei_count: int, intervals: list[Interval]) -> float | None:
    """Syllable nuclei per second of phonation. None when there is no speech at all."""
    speech_ms = sum(i.duration_ms for i in intervals if i.kind == "speech")
    if speech_ms == 0:
        return None
    return nuclei_count * 1000 / speech_ms


def pauses(intervals: list[Interval], threshold_ms: int) -> list[Interval]:
    """Silences at or above the threshold. Thresholding is a filter over stored data."""
    return [i for i in intervals if i.kind == "silence" and i.duration_ms >= threshold_ms]


def pause_stats(
    intervals: list[Interval],
    threshold_ms: int,
    total_duration_ms: int,
    histogram_edges_ms: tuple[int, ...] = DEFAULT_HISTOGRAM_EDGES_MS,
) -> PauseStats:
    ps = pauses(intervals, threshold_ms)
    durations = [p.duration_ms for p in ps]

    bins = []
    for i, lo in enumerate(histogram_edges_ms):
        hi = histogram_edges_ms[i + 1] if i + 1 < len(histogram_edges_ms) else None
        count = sum(1 for d in durations if d >= lo and (hi is None or d < hi))
        bins.append(HistogramBin(lo_ms=lo, hi_ms=hi, count=count))

    return PauseStats(
        count=len(ps),
        total_ms=sum(durations),
        mean_ms=sum(durations) / len(durations) if durations else None,
        max_ms=max(durations) if durations else None,
        per_minute=len(ps) * 60_000 / total_duration_ms,
        histogram=bins,
    )


def trim_edge_silence(intervals: list[Interval]) -> list[Interval]:
    """Drop a leading and a trailing silence. The silence before a game turn is response
    latency and the silence after it is the player reaching for the button; neither is a
    pause within speech. Timestamps are left as they are so word timings still line up."""
    start, end = 0, len(intervals)
    if intervals and intervals[0].kind == "silence":
        start = 1
    if end > start and intervals[-1].kind == "silence":
        end -= 1
    return intervals[start:end]


def speaking_window_ms(intervals: list[Interval]) -> int:
    """From the first speech to the last: the denominator for a turn's rates."""
    speech = [i for i in intervals if i.kind == "speech"]
    if not speech:
        return 0
    return speech[-1].end_ms - speech[0].start_ms
