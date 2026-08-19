"""Pause location classification (M5): mid-clause vs end-clause. NEVER pooled.

Boundary evidence comes from two heuristic sources supplied by the caller:
restored punctuation labels (one per word) and parser-detected clause starts.
Both are edges (see loquor.modeb.clause_engines); this module is pure.
"""

from dataclasses import dataclass
from typing import Literal

from loquor.models import Interval

PauseLocationKind = Literal["mid_clause", "end_clause", "edge"]

# Punctuation labels that close a clause. Comma alone is ambiguous (lists, apposition)
# and does NOT count; a comma boundary only emerges when the parser also marks the
# next word as a clause start.
_CLAUSE_FINAL_LABELS = {".", "?", "!", ":", ";"}


@dataclass(frozen=True)
class PauseLocation:
    pause: Interval
    location: PauseLocationKind
    gap: int | None  # index of the last timed word before the pause, if any


def boundary_gaps(punct_labels: list[str], clause_starts: list[int]) -> set[int]:
    """Inter-word gap indices that are clause boundaries.

    Gap i sits between word i and word i+1. A gap is a boundary when word i carries
    clause-final punctuation, or word i+1 begins a new clause per the parser.
    """
    gaps = {
        i for i, label in enumerate(punct_labels) if label in _CLAUSE_FINAL_LABELS
    }
    gaps |= {start - 1 for start in clause_starts if start > 0}
    return gaps


def classify_pauses(
    pauses: list[Interval],
    word_spans: list[tuple[int | None, int | None]],
    boundaries: set[int],
) -> list[PauseLocation]:
    """Locate each pause relative to the word sequence and clause boundaries.

    A pause is an 'edge' when no timed word precedes or follows it (leading/trailing
    silence — not a within-utterance pause). Otherwise its gap is the index of the
    last timed word ending before the pause midpoint.
    """
    timed = [
        (i, start, end)
        for i, (start, end) in enumerate(word_spans)
        if start is not None and end is not None
    ]
    result: list[PauseLocation] = []
    for pause in pauses:
        mid = (pause.start_ms + pause.end_ms) / 2
        before = [i for i, _, end in timed if end <= mid]
        after = [i for i, start, _ in timed if start >= mid]
        if not before or not after:
            result.append(PauseLocation(pause, "edge", gap=None))
            continue
        gap = before[-1]
        location: PauseLocationKind = "end_clause" if gap in boundaries else "mid_clause"
        result.append(PauseLocation(pause, location, gap=gap))
    return result
