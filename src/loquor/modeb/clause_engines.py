"""Clause-evidence edges: punctuation restoration + dependency-parse clause starts.

The upstream `deepmultilingualpunctuation` wrapper is dormant (2022) and broken
against current transformers, so the ~40 lines we need are implemented here directly
against the same model, `oliverguhr/fullstop-punctuation-multilang-large` (local HF).

Caveat carried through to the UI: the punctuation model was trained on parliamentary
speech; restored punctuation over disfluent L2 speech is evidence, not ground truth.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

from loquor.loading import heavy_load
from loquor.metrics.repair import _is_filler

PUNCTUATION_MODEL = "oliverguhr/fullstop-punctuation-multilang-large"
SPACY_MODEL = "en_core_web_sm"

# Subordinators/coordinators whose token starts a new clause when attached to a verb.
_CLAUSE_START_DEPS = {"mark", "cc"}
_VERBAL_POS = {"VERB", "AUX"}


@dataclass(frozen=True)
class ClauseAnnotation:
    punct_labels: list[str]  # one restored-punctuation label per word ('0', '.', ',' ...)
    clause_starts: list[int]  # word indices that begin a new clause


class ClauseAnnotator(Protocol):
    def annotate(self, words: list[str]) -> ClauseAnnotation: ...


def labels_from_tokens(
    words: list[str], tokens: list[tuple[int, int, str]]
) -> list[str]:
    """Map subtoken labels (char offsets into ' '.join(words)) to one label per word.

    The label of the last subtoken overlapping a word wins; words with no subtoken
    get '0'.
    """
    labels = ["0"] * len(words)
    offset = 0
    spans: list[tuple[int, int]] = []
    for w in words:
        spans.append((offset, offset + len(w)))
        offset += len(w) + 1
    for i, (w_start, w_end) in enumerate(spans):
        for t_start, t_end, label in tokens:
            if t_start < w_end and t_end > w_start:
                labels[i] = label
    return labels


def _clean_for_nlp(word: str) -> str:
    # [UM] -> um: keep one token per word so index mapping survives the parser
    return word.strip("[]").lower() if word.startswith("[") and word.endswith("]") else word


@lru_cache(maxsize=1)
def _punct_pipeline() -> Any:
    with heavy_load():
        from transformers import pipeline

        return pipeline("token-classification", model=PUNCTUATION_MODEL,
                        aggregation_strategy="none")


@lru_cache(maxsize=1)
def _nlp() -> Any:
    with heavy_load():
        import spacy

        return spacy.load(SPACY_MODEL, disable=["ner", "lemmatizer"])


class FullstopSpacyAnnotator:
    """Real engine: fullstop punctuation labels + spaCy mark/cc clause starts."""

    def annotate(self, words: list[str]) -> ClauseAnnotation:
        if not words:
            return ClauseAnnotation([], [])
        clean = [_clean_for_nlp(w) for w in words]
        text = " ".join(clean)

        raw = _punct_pipeline()(text)
        labels = labels_from_tokens(
            clean, [(int(t["start"]), int(t["end"]), str(t["entity"])) for t in raw]
        )

        # Rebuild the text with restored punctuation so the parser sees structure;
        # each source word remains one whitespace-separated chunk.
        punctuated = " ".join(
            w + (label if label != "0" else "") for w, label in zip(clean, labels, strict=True)
        )
        doc = _nlp()(punctuated)

        # Map parser tokens back to word indices by counting whitespace chunks.
        chunk_start_chars = []
        offset = 0
        for w, label in zip(clean, labels, strict=True):
            chunk_start_chars.append(offset)
            offset += len(w) + (0 if label == "0" else len(label)) + 1

        def word_index(char_idx: int) -> int:
            lo = 0
            for i, start in enumerate(chunk_start_chars):
                if start <= char_idx:
                    lo = i
            return lo

        clause_starts = sorted(
            {
                word_index(tok.idx)
                for tok in doc
                if (tok.dep_ in _CLAUSE_START_DEPS and tok.head.pos_ in _VERBAL_POS)
                or (tok.is_sent_start and not tok.is_punct)
            }
        )
        # A filler never opens a clause; it just precedes one.
        clause_starts = [i for i in clause_starts if not _is_filler(words[i])]
        return ClauseAnnotation(punct_labels=labels, clause_starts=clause_starts)
