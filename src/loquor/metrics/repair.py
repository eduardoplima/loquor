"""Repair metrics — Mode B ONLY. Pure functions over transcript words and intervals.

Trap #4: these depend on a verbatim transcript. CrisperWhisper preserves fillers
([UM]/[UH]), repetitions, and cutoffs far better than stock Whisper, but every repair
metric still carries a confidence flag at the API layer, and filled pauses get an
acoustic cross-check (phonation with no aligned word).
"""

import re

from loquor.models import Interval

_FILLER_WORDS = {"um", "uh", "er", "hm", "mm", "hmm", "mhm"}
_MAX_REPEAT_NGRAM = 3


def _norm(word: str) -> str:
    return re.sub(r"[^a-z']", "", word.lower())


def _is_filler(word: str) -> bool:
    return _norm(word) in _FILLER_WORDS


def filled_pause_indices(words: list[str]) -> list[int]:
    """Indices of filler tokens ([UM], um, uh, ...) in the transcript."""
    return [i for i, w in enumerate(words) if _is_filler(w)]


def repetition_count(words: list[str]) -> int:
    """Immediate word/phrase repetitions, fillers ignored ("I um I" counts).

    Greedy scan for adjacent repeated n-grams (n up to 3); a triple repeat counts
    as two repetitions.
    """
    content = [_norm(w) for w in words if not _is_filler(w) and _norm(w)]
    count = 0
    i = 0
    while i < len(content):
        for n in range(_MAX_REPEAT_NGRAM, 0, -1):
            if i + 2 * n <= len(content) and content[i : i + n] == content[i + n : i + 2 * n]:
                count += 1
                i += n  # step over the first copy; a triple repeat counts again
                break
        else:
            i += 1
    return count


def false_start_count(words: list[str]) -> int:
    """Abandoned words the verbatim ASR marked with a trailing cutoff hyphen.

    A deliberately conservative heuristic; constituent-level false starts need
    syntactic structure (M5+) and this count is flagged low-confidence in the UI.
    """
    return sum(1 for w in words if re.fullmatch(r"[A-Za-z']+-", w.strip()))


def unaligned_phonation(
    intervals: list[Interval], word_spans_ms: list[tuple[int, int]], min_ms: int
) -> list[Interval]:
    """Speech (VAD) regions not covered by any transcript word: candidate filled
    pauses the ASR may have dropped. Acoustic complement to filled_pause_indices."""
    if min_ms <= 0:
        raise ValueError("min_ms must be positive")
    spans = sorted(word_spans_ms)
    result: list[Interval] = []
    for interval in intervals:
        if interval.kind != "speech":
            continue
        cursor = interval.start_ms
        for start, end in spans:
            if end <= cursor or start >= interval.end_ms:
                continue
            if start - cursor >= min_ms:
                result.append(Interval(kind="speech", start_ms=cursor, end_ms=start))
            cursor = max(cursor, end)
        if interval.end_ms - cursor >= min_ms:
            result.append(Interval(kind="speech", start_ms=cursor, end_ms=interval.end_ms))
    return result
