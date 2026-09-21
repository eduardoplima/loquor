"""Mode B speaking analysis: verbatim transcript with timings and syllable counts."""

from dataclasses import dataclass
from pathlib import Path

from loquor.asr import Transcriber, TranscriptWord, transcribe_words
from loquor.modea.align import ReferenceAligner
from loquor.modeb.clause_engines import ClauseAnnotator
from loquor.modeb.syllables import SyllableMethod, count_syllables


@dataclass(frozen=True)
class SpokenWord:
    position: int
    text: str
    start_ms: int | None
    end_ms: int | None
    syllables: int
    syllable_method: SyllableMethod
    punct_label: str = "0"  # restored punctuation following this word ('0' = none)
    is_clause_start: bool = False


def analyze_speaking(
    wav_path: Path,
    transcriber: Transcriber,
    aligner: ReferenceAligner,
    annotator: ClauseAnnotator,
    language: str = "en",
) -> list[SpokenWord]:
    """Transcribe, then annotate. The drills do both in one request."""
    transcript = transcribe_words(transcriber, wav_path, language)
    return annotate_transcript(wav_path, transcript, aligner, annotator)


def annotate_transcript(
    wav_path: Path,
    transcript: list[TranscriptWord],
    aligner: ReferenceAligner,
    annotator: ClauseAnnotator,
) -> list[SpokenWord]:
    """Attach CTC-aligned timings (fallback: ASR timing), syllables, and clause evidence
    (restored punctuation + parser clause starts) to an existing transcript.

    Separate from transcription so a game turn can be transcribed once in the request and
    annotated later: the report then describes exactly the words the game master saw."""
    texts = [w.text for w in transcript]
    spans = aligner.align(wav_path, texts)
    annotation = annotator.annotate(texts)
    clause_start_set = set(annotation.clause_starts)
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
                punct_label=annotation.punct_labels[position],
                is_clause_start=position in clause_start_set,
            )
        )
    return rows
