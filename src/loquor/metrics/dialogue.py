"""Dialogue metrics: one game session, many short turns, pooled. Pure.

Why pooled: mean length of run on one five-second turn is noise, and the mean of twelve
such noises is still noise. Every rate here is a ratio of sums across turns (syllables,
phonation, speaking window), runs are concatenated before their mean is taken, and pause
locations are counted per kind and summed. Nothing here is a per-turn average.

Why the edges are trimmed: the silence before a turn is the player deciding what to say
(response latency, its own metric) and the silence after it is reaching for the button.
Neither is a pause within speech.
"""

import statistics
from dataclasses import dataclass, field

from loquor.metrics.acoustic import pauses, speaking_window_ms, trim_edge_silence
from loquor.metrics.fluency import TimedWord, run_lengths
from loquor.metrics.repair import false_start_count, filled_pause_indices, repetition_count
from loquor.modeb.clauses import classify_pauses
from loquor.modeb.syllables import SyllableMethod
from loquor.models import Interval

SHORT_TURN_SYLLABLES = 5  # fewer: the turn's runs are left out of mean length of run
LOW_DATA_MIN_WINDOW_MS = 30_000
LOW_DATA_MIN_SYLLABLES = 60
SPEECH_AT_START_MS = 50  # speech this early means the player spoke before the recorder was ready

LATENCY_CAVEAT = (
    "From the end of the last line to the first detected speech: the browser's clock for "
    "the gap up to the tap, plus the acoustic onset. It includes the time to reach for the "
    "button. Replayed turns and turns that began mid-word are excluded from the summary."
)


@dataclass(frozen=True)
class TurnWord:
    text: str
    start_ms: int | None
    end_ms: int | None
    syllables: int
    syllable_method: SyllableMethod = "cmudict"


@dataclass(frozen=True)
class TurnData:
    """One analysed player turn, as read back from its raw rows."""

    intervals: list[Interval]
    words: list[TurnWord]
    nuclei_count: int
    pre_record_gap_ms: int | None
    replay_count: int
    boundary_gaps: set[int] = field(default_factory=set)  # from modeb.clauses.boundary_gaps


@dataclass(frozen=True)
class TurnLatency:
    latency_ms: int | None
    flags: tuple[str, ...]


@dataclass(frozen=True)
class LatencySummary:
    median_ms: float | None
    mean_ms: float | None
    measured: int
    flagged: int
    caveat: str = LATENCY_CAVEAT


@dataclass(frozen=True)
class DialogueMetrics:
    turn_count: int
    total_window_ms: int
    total_phonation_ms: int
    total_syllables: int
    speech_rate: float | None
    articulation_rate_text: float | None
    articulation_rate_acoustic: float | None
    phonation_time_ratio: float | None
    mean_length_of_run: float | None
    short_turn_count: int
    pause_count: int
    mean_pause_ms: float | None
    pauses_per_minute: float | None
    mid_clause_pauses: int
    end_clause_pauses: int
    mid_clause_pauses_per_minute: float | None
    end_clause_pauses_per_minute: float | None
    filled_pauses: int
    repetitions: int
    false_starts: int
    syllable_fallback_rate: float | None
    latency: LatencySummary
    low_data: bool


def _per_minute(count: int, window_ms: int) -> float | None:
    return count / (window_ms / 60_000) if window_ms else None


def response_latencies(turns: list[TurnData]) -> list[TurnLatency]:
    """Client gap plus acoustic onset, per turn, with the reasons not to trust it."""
    out = []
    for turn in turns:
        flags = []
        onset: int | None = None
        if turn.intervals and turn.intervals[0].kind == "speech":
            onset = turn.intervals[0].start_ms
            if onset < SPEECH_AT_START_MS:
                flags.append("speech_at_start")
        elif turn.intervals:
            onset = turn.intervals[0].end_ms  # the leading silence ends where speech begins
        if turn.replay_count:
            flags.append("replayed")
        if turn.pre_record_gap_ms is None:
            flags.append("missing_client_gap")
        latency = (
            turn.pre_record_gap_ms + onset
            if turn.pre_record_gap_ms is not None and onset is not None else None
        )
        out.append(TurnLatency(latency, tuple(flags)))
    return out


def pooled_metrics(turns: list[TurnData], threshold_ms: int) -> DialogueMetrics:
    window = phonation = syllables = nuclei = 0
    all_runs: list[int] = []
    short_turns = 0
    pause_durations: list[int] = []
    mid = end = fillers = repetitions = false_starts = 0
    estimated = counted = 0

    for turn in turns:
        inner = trim_edge_silence(turn.intervals)
        window += speaking_window_ms(turn.intervals)
        phonation += sum(i.duration_ms for i in inner if i.kind == "speech")
        turn_syllables = sum(w.syllables for w in turn.words)
        syllables += turn_syllables
        nuclei += turn.nuclei_count
        counted += len(turn.words)
        estimated += sum(1 for w in turn.words if w.syllable_method != "cmudict")

        turn_pauses = pauses(inner, threshold_ms)
        pause_durations += [p.duration_ms for p in turn_pauses]
        timed = [TimedWord(w.text, w.start_ms, w.end_ms, w.syllables) for w in turn.words]
        if turn_syllables >= SHORT_TURN_SYLLABLES:
            all_runs += run_lengths(timed, turn_pauses)  # a turn boundary always ends a run
        elif turn.words:
            short_turns += 1
        for located in classify_pauses(
            turn_pauses, [(w.start_ms, w.end_ms) for w in turn.words], turn.boundary_gaps
        ):
            if located.location == "mid_clause":
                mid += 1
            elif located.location == "end_clause":
                end += 1

        texts = [w.text for w in turn.words]  # per turn: "yes | yes" across turns is no repeat
        fillers += len(filled_pause_indices(texts))
        repetitions += repetition_count(texts)
        false_starts += false_start_count(texts)

    latencies = response_latencies(turns)
    clean = [x.latency_ms for x in latencies if x.latency_ms is not None and not x.flags]
    latency = LatencySummary(
        median_ms=statistics.median(clean) if clean else None,
        mean_ms=statistics.fmean(clean) if clean else None,
        measured=len(clean),
        flagged=sum(1 for x in latencies if x.flags),
    )
    return DialogueMetrics(
        turn_count=len(turns),
        total_window_ms=window,
        total_phonation_ms=phonation,
        total_syllables=syllables,
        speech_rate=syllables * 1000 / window if window else None,
        articulation_rate_text=syllables * 1000 / phonation if phonation else None,
        articulation_rate_acoustic=nuclei * 1000 / phonation if phonation else None,
        phonation_time_ratio=phonation / window if window else None,
        mean_length_of_run=sum(all_runs) / len(all_runs) if all_runs else None,
        short_turn_count=short_turns,
        pause_count=len(pause_durations),
        mean_pause_ms=statistics.fmean(pause_durations) if pause_durations else None,
        pauses_per_minute=_per_minute(len(pause_durations), window),
        mid_clause_pauses=mid,
        end_clause_pauses=end,
        mid_clause_pauses_per_minute=_per_minute(mid, window),
        end_clause_pauses_per_minute=_per_minute(end, window),
        filled_pauses=fillers,
        repetitions=repetitions,
        false_starts=false_starts,
        syllable_fallback_rate=estimated / counted if counted else None,
        latency=latency,
        low_data=window < LOW_DATA_MIN_WINDOW_MS or syllables < LOW_DATA_MIN_SYLLABLES,
    )
