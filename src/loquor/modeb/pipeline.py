"""Mode B speaking analysis: verbatim transcript with timings and syllable counts."""

from dataclasses import dataclass
from pathlib import Path

from loquor.asr import Transcriber
from loquor.modea.align import ReferenceAligner
from loquor.modeb.syllables import SyllableMethod, count_syllables


@dataclass(frozen=True)
class SpokenWord:
    position: int
    text: str
    start_ms: int | None
    end_ms: int | None
    syllables: int
    syllable_method: SyllableMethod


def analyze_speaking(
    wav_path: Path, transcriber: Transcriber, aligner: ReferenceAligner
) -> list[SpokenWord]:
    """Transcribe and attach CTC-aligned timings (fallback: ASR timing) + syllables."""
    transcript = transcriber.transcribe(wav_path)
    spans = aligner.align(wav_path, [w.text for w in transcript])
    rows: list[SpokenWord] = []
    for position, (word, span) in enumerate(zip(transcript, spans, strict=True)):
        count, method = count_syllables(word.text)
        rows.append(
            SpokenWord(
                position=position,
                text=word.text,
                start_ms=span.start_ms if span.start_ms is not None else word.start_ms,
                end_ms=span.end_ms if span.end_ms is not None else word.end_ms,
                syllables=count,
                syllable_method=method,
            )
        )
    return rows
