"""Shared fake ASR/alignment engines so API tests never load real models."""

from pathlib import Path

from loquor.asr import TranscriptWord
from loquor.modea.align import AlignmentSpan
from loquor.pronunciation.models import AssessmentResult, WordAssessment
from loquor.pronunciation.words import assessment_words


class FakeTranscriber:
    def __init__(self, words: list[tuple[str, int, int]] | None = None) -> None:
        default = [("hello", 100, 400), ("world", 500, 900)]
        self.words = [TranscriptWord(t, s, e) for t, s, e in (words or default)]

    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        return self.words


class FakeAligner:
    """Echoes each word's index into a deterministic span unless given explicit spans."""

    def __init__(self, spans: list[tuple[int | None, int | None, float | None]] | None = None):
        self.spans = [AlignmentSpan(s, e, c) for s, e, c in spans] if spans else None

    def align(self, wav_path: Path, words: list[str]) -> list[AlignmentSpan]:
        if self.spans is not None:
            assert len(words) == len(self.spans)
            return self.spans
        return [AlignmentSpan(i * 100 + 5, i * 100 + 85, 0.9) for i in range(len(words))]


class FakeAnnotator:
    """Marks word 3 as a clause start and the last word as sentence-final."""

    def annotate(self, words):  # type: ignore[no-untyped-def]
        from loquor.modeb.clause_engines import ClauseAnnotation

        labels = ["0"] * len(words)
        if labels:
            labels[-1] = "."
        return ClauseAnnotation(punct_labels=labels, clause_starts=[3] if len(words) > 3 else [])


class FakePronunciationAssessor:
    def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
        return AssessmentResult(
            transcript=transcript,
            model_version="test-model",
            words=[
                WordAssessment(
                    position=i,
                    word=word,
                    status="experimental",
                    score=84.0,
                )
                for i, word in enumerate(assessment_words(transcript, "en"))
            ],
        )
