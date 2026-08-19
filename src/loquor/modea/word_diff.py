"""Needleman-Wunsch word alignment of an ASR transcript against a reference text.

Pure: words in, ops out. Similar words align as substitutions (likely mispronunciation
or ASR mishearing); dissimilar extra/missing words become insertions/skips.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

DiffOpKind = Literal["match", "substitute", "skip", "insert"]

# Alignment scores. A substitution of similar words beats skip+insert; a substitution
# of totally dissimilar words is level with skip+insert, and match anchors dominate.
MATCH_SCORE = 2.0
GAP_PENALTY = -1.0


@dataclass(frozen=True)
class DiffOp:
    op: DiffOpKind
    ref_index: int | None
    ref_word: str | None
    spoken_index: int | None
    spoken_word: str | None


def normalize_word(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower())


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def diff_words(reference: list[str], spoken: list[str]) -> list[DiffOp]:
    ref_norm = [normalize_word(w) for w in reference]
    spk_norm = [normalize_word(w) for w in spoken]
    n, m = len(ref_norm), len(spk_norm)

    # score[i][j]: best score aligning ref[:i] with spoken[:j]
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        score[i][0] = i * GAP_PENALTY
    for j in range(1, m + 1):
        score[0][j] = j * GAP_PENALTY
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if ref_norm[i - 1] == spk_norm[j - 1]:
                pair = MATCH_SCORE
            else:
                # in [-2, 0]: similar words ≈ 0 (better than two gaps), dissimilar ≈ -2
                pair = 2 * _similarity(ref_norm[i - 1], spk_norm[j - 1]) - 2
            score[i][j] = max(
                score[i - 1][j - 1] + pair,
                score[i - 1][j] + GAP_PENALTY,
                score[i][j - 1] + GAP_PENALTY,
            )

    ops: list[DiffOp] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0:
            pair = (
                MATCH_SCORE
                if ref_norm[i - 1] == spk_norm[j - 1]
                else 2 * _similarity(ref_norm[i - 1], spk_norm[j - 1]) - 2
            )
            if score[i][j] == score[i - 1][j - 1] + pair:
                ops.append(
                    DiffOp(
                        op="match" if ref_norm[i - 1] == spk_norm[j - 1] else "substitute",
                        ref_index=i - 1,
                        ref_word=reference[i - 1],
                        spoken_index=j - 1,
                        spoken_word=spoken[j - 1],
                    )
                )
                i, j = i - 1, j - 1
                continue
        if i > 0 and score[i][j] == score[i - 1][j] + GAP_PENALTY:
            ops.append(
                DiffOp(op="skip", ref_index=i - 1, ref_word=reference[i - 1],
                       spoken_index=None, spoken_word=None)
            )
            i -= 1
        else:
            ops.append(
                DiffOp(op="insert", ref_index=None, ref_word=None,
                       spoken_index=j - 1, spoken_word=spoken[j - 1])
            )
            j -= 1
    ops.reverse()
    return ops


def accuracy(ops: list[DiffOp]) -> float:
    """Fraction of reference words read correctly. 0.0 for an empty reference."""
    ref_total = sum(1 for o in ops if o.ref_index is not None)
    if ref_total == 0:
        return 0.0
    return sum(1 for o in ops if o.op == "match") / ref_total
