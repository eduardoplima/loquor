"""The loaded JURIX content, and the pure helpers the routes lean on."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from loquor.jurix.content import DrillItem, JurixContent, load_content
from loquor.pronunciation.models import AssessmentResult

MIN_CLIP_MS = 250
MAX_CLIP_MS = 30_000
WEAK_WORD_LIMIT = 20
WEAK_WORD_WINDOW = 3
PLAYBACK_PAD_MS = 60
# The same word pattern `pronunciation.lexicon.targets` splits a transcript with.
_WORD = re.compile(r"[\w]+(?:['’][\w]+)*")


class JurixService:
    """Holds the content loaded from one directory. Without a directory it is empty and
    `configured` is False: the routes exist, the tab shows a hint."""

    def __init__(self, directory: Path | None) -> None:
        self.directory = directory
        self.content = self._load()

    @property
    def configured(self) -> bool:
        return self.directory is not None

    def _load(self) -> JurixContent:
        if self.directory is None:
            return JurixContent([], {}, {}, [], [])
        return load_content(self.directory)

    def reload(self) -> None:
        self.content = self._load()  # one assignment: a request never sees a half-loaded one

    def find_item(self, item_id: str) -> DrillItem | None:
        """The first item with this id. Identical sentences in two scripts share an id and
        have the same `spoken`, so any of them will do."""
        return next((i for i in self.content.items if i.id == item_id), None)


def spoken_words(spoken: str) -> set[str]:
    return {w.replace("’", "'").lower() for w in _WORD.findall(spoken)}


@dataclass(frozen=True)
class WeakWord:
    word: str
    mean_score: float
    n: int
    item_ids: list[str]


def weak_words(
    results: Sequence[AssessmentResult],
    items: Sequence[DrillItem],
    limit: int = WEAK_WORD_LIMIT,
    window: int = WEAK_WORD_WINDOW,
) -> list[WeakWord]:
    """The words scored lowest lately. `results` are in attempt order, oldest first. A word
    scored more than once in an attempt counts once, at its mean; only its last `window`
    attempts are averaged, so a fixed word stops being flagged. `item_ids` are the current
    items that contain the word, so the UI can link to a drill."""
    history: dict[str, list[float]] = {}
    for result in results:
        per_attempt: dict[str, list[float]] = {}
        for row in result.words:
            if row.status == "experimental" and row.score is not None:
                per_attempt.setdefault(row.word.lower(), []).append(row.score)
        for word, scores in per_attempt.items():
            history.setdefault(word, []).append(sum(scores) / len(scores))

    containing: dict[str, list[str]] = {}
    for item in items:
        for word in spoken_words(item.spoken):
            ids = containing.setdefault(word, [])
            if item.id not in ids:
                ids.append(item.id)

    ranked = []
    for word, scores in history.items():
        recent = scores[-window:]
        ranked.append(
            WeakWord(word, round(sum(recent) / len(recent), 1), len(recent),
                     containing.get(word, []))
        )
    ranked.sort(key=lambda w: (w.mean_score, w.word))
    return ranked[:limit]


def attempt_score(result: AssessmentResult) -> float | None:
    """Mean of the scored words' scores, None when no word was scored."""
    scores = [w.score for w in result.words if w.status == "experimental" and w.score is not None]
    return round(sum(scores) / len(scores), 1) if scores else None


def attach_word_playback(result: AssessmentResult, duration_ms: int) -> None:
    """Give each aligned word a clip window for "Listen to my voice": the word's own span plus
    a little padding, never reaching into a neighbouring aligned word. The drills have no ASR
    word timings, so the assessment's own alignment stands in for them."""
    for row in result.words:
        row.playback_start_ms = row.playback_end_ms = None
    timed = [(i, w) for i, w in enumerate(result.words)
             if w.start_ms is not None and w.end_ms is not None]
    for k, (_, row) in enumerate(timed):
        assert row.start_ms is not None and row.end_ms is not None
        left = timed[k - 1][1].end_ms if k else 0
        right = timed[k + 1][1].start_ms if k + 1 < len(timed) else duration_ms
        if left is None or right is None:
            continue
        start = max(0, left, row.start_ms - PLAYBACK_PAD_MS)
        end = min(duration_ms, right, row.end_ms + PLAYBACK_PAD_MS)
        if start <= row.start_ms and row.end_ms <= end and end > start:
            row.playback_start_ms, row.playback_end_ms = start, end
