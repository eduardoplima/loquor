"""Mode A reading analysis: transcript diff + word timings merged into render rows.

Pure logic here; ASR and alignment engines are injected (see loquor.asr / align).
"""

from dataclasses import dataclass
from pathlib import Path

from loquor.asr import Transcriber, transcribe_words
from loquor.modea.align import ReferenceAligner
from loquor.modea.word_diff import DiffOp, DiffOpKind, diff_words


@dataclass(frozen=True)
class AlignedWord:
    text: str
    start_ms: int
    end_ms: int
    confidence: float | None


@dataclass(frozen=True)
class ReadingWord:
    position: int
    op: DiffOpKind
    ref_index: int | None
    ref_word: str | None
    spoken_word: str | None
    start_ms: int | None
    end_ms: int | None
    confidence: float | None


def analyze_reading(
    wav_path: Path,
    reference_body: str,
    transcriber: Transcriber,
    aligner: ReferenceAligner,
    language: str = "en",
) -> list[ReadingWord]:
    """Transcribe, diff against the reference, and attach forced-alignment timings.

    Timing preference per spoken word: CTC alignment span (with confidence), falling
    back to the ASR's own timestamp (confidence None) when unalignable.
    """
    transcript = transcribe_words(transcriber, wav_path, language)
    spoken_texts = [w.text for w in transcript]
    spans = aligner.align(wav_path, spoken_texts)

    spoken_aligned = [
        AlignedWord(
            text=word.text,
            start_ms=span.start_ms if span.start_ms is not None else word.start_ms,
            end_ms=span.end_ms if span.end_ms is not None else word.end_ms,
            confidence=span.confidence,
        )
        for word, span in zip(transcript, spans, strict=True)
    ]
    ops = diff_words(reference_body.split(), spoken_texts)
    return merge_reading(ops, spoken_aligned)


def reading_accuracy(rows: list[ReadingWord]) -> float:
    """Fraction of reference words read correctly. 0.0 for an empty reference."""
    ref_total = sum(1 for r in rows if r.ref_index is not None)
    if ref_total == 0:
        return 0.0
    return sum(1 for r in rows if r.op == "match") / ref_total


def merge_reading(ops: list[DiffOp], spoken_aligned: list[AlignedWord]) -> list[ReadingWord]:
    """Attach spoken-word timings/confidence to diff ops, in render order.

    spoken_aligned must be parallel to the spoken word list the diff was computed from.
    """
    spoken_needed = 1 + max(
        (o.spoken_index for o in ops if o.spoken_index is not None), default=-1
    )
    if len(spoken_aligned) < spoken_needed:
        raise ValueError(
            f"spoken_aligned has {len(spoken_aligned)} words, diff references {spoken_needed}"
        )

    rows: list[ReadingWord] = []
    for position, op in enumerate(ops):
        timing = spoken_aligned[op.spoken_index] if op.spoken_index is not None else None
        rows.append(
            ReadingWord(
                position=position,
                op=op.op,
                ref_index=op.ref_index,
                ref_word=op.ref_word,
                spoken_word=op.spoken_word,
                start_ms=timing.start_ms if timing else None,
                end_ms=timing.end_ms if timing else None,
                confidence=timing.confidence if timing else None,
            )
        )
    return rows
