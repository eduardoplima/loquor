"""Text-based syllable estimation (trap #5: estimates, with the method recorded).

CMUdict lookup first (count stress-marked phones); rule-based estimate for OOV words.
The fallback rate is surfaced, never hidden.
"""

import re
from dataclasses import dataclass
from typing import Literal

import pronouncing
import syllables as syllables_pkg

SyllableMethod = Literal["cmudict", "rule", "none"]

# CrisperWhisper filler tokens are single vocalizations, not dictionary words.
_FILLERS = {"um", "uh", "er", "hm", "mm", "hmm", "mhm"}


def _normalize(word: str) -> str:
    return re.sub(r"[^a-z']", "", word.lower())


def count_syllables(word: str) -> tuple[int, SyllableMethod]:
    w = _normalize(word)
    if not w:
        return 0, "none"
    if w in _FILLERS:
        return 1, "cmudict"
    phones = pronouncing.phones_for_word(w)
    if phones:
        return pronouncing.syllable_count(phones[0]), "cmudict"
    return max(1, syllables_pkg.estimate(w)), "rule"


@dataclass(frozen=True)
class SyllableCounts:
    per_word: list[tuple[int, SyllableMethod]]
    total: int
    fallback_rate: float  # fraction of words that needed the rule-based estimate


def syllable_counts(words: list[str]) -> SyllableCounts:
    per_word = [count_syllables(w) for w in words]
    rule_count = sum(1 for _, m in per_word if m == "rule")
    return SyllableCounts(
        per_word=per_word,
        total=sum(c for c, _ in per_word),
        fallback_rate=rule_count / len(per_word) if per_word else 0.0,
    )
