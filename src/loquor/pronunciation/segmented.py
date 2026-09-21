"""Bound local inference calls while retaining original recording coordinates."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from loquor.modeb.pipeline import SpokenWord
from loquor.pronunciation.clips import wav_clip, wav_duration_ms
from loquor.pronunciation.models import AssessmentResult, PronunciationAssessor
from loquor.pronunciation.words import assessment_words as word_tokens


class AssessmentError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def canonical(words: list[str]) -> list[str]:
    return [w.casefold().replace("’", "'") for w in words]


@dataclass
class Unit:
    words: list[str]
    start: int
    end: int


@dataclass
class Chunk:
    transcript: str
    start: int
    end: int


def alignment_error() -> AssessmentError:
    return AssessmentError("alignment_unavailable",
                           "The transcript and word timings cannot safely split this recording.")


def plan_chunks(transcript: str, stored: list[SpokenWord], duration: int,
                language: str) -> list[Chunk]:
    expected = word_tokens(transcript, language)
    if not expected or canonical(expected) != canonical(word_tokens(
            " ".join(w.text for w in stored), language)):
        raise alignment_error()
    stored = [w for w in stored if word_tokens(w.text, language)
              or any(c in w.text for c in "'’-")]
    units: list[Unit] = []
    cursor = position = 0
    while cursor < len(stored):
        for end in range(cursor + 1, len(stored) + 1):
            words = word_tokens(" ".join(w.text for w in stored[cursor:end]), language)
            if words and canonical(words) == canonical(expected[position:position + len(words)]):
                spans = stored[cursor:end]
                previous = units[-1].end if units else 0
                for span in spans:
                    if (span.start_ms is None or span.end_ms is None
                            or not previous <= span.start_ms < span.end_ms <= duration):
                        raise alignment_error()
                    previous = span.end_ms
                start_ms, end_ms = spans[0].start_ms, spans[-1].end_ms
                assert start_ms is not None and end_ms is not None
                units.append(Unit(expected[position:position + len(words)], start_ms, end_ms))
                cursor, position = end, position + len(words)
                break
            if len(words) > 1:
                raise alignment_error()
        else:
            raise alignment_error()
    if position != len(expected):
        raise alignment_error()

    # Dynamic partitioning avoids leaving a final word too short for inference.
    # Each candidate contains at most 150 words, bounding the inner search.
    choices: dict[int, tuple[int, Chunk]] = {}
    for first in range(len(units) - 1, -1, -1):
        start = max(0, units[first].start - 60, units[first - 1].end if first else 0)
        words = []
        for last in range(first, len(units)):
            words.extend(units[last].words)
            text = " ".join(words)
            finish = min(duration, units[last].end + 60,
                         units[last + 1].start if last + 1 < len(units) else duration)
            if finish - start > 30000 or len(words) > 150 or len(text) > 5000:
                break
            if finish - start >= 250 and (last + 1 == len(units) or last + 1 in choices):
                choices[first] = (last + 1, Chunk(text, start, finish))
    if 0 not in choices:
        raise alignment_error()
    chunks = []
    first = 0
    while first < len(units):
        first, chunk = choices[first]
        chunks.append(chunk)
    return chunks


def validate_words(result: AssessmentResult, expected: list[str]) -> None:
    if canonical([w.word for w in result.words]) != canonical(expected):
        raise AssessmentError("processing_failed",
                              "Assessment returned an unexpected word sequence.")


def assess_recording(assessor: PronunciationAssessor, path: Path, transcript: str,
                     stored: list[SpokenWord], language: str) -> AssessmentResult:
    duration = wav_duration_ms(path)
    if not 250 <= duration <= 300000:
        raise AssessmentError("invalid_duration",
                              "Recordings must last between 0.25 and 300 seconds.")
    words = word_tokens(transcript, language)
    if duration <= 30000 and len(words) <= 150 and len(transcript) <= 5000:
        result = assessor.assess(path, transcript)
        validate_words(result, words)
        return result
    chunks = plan_chunks(transcript, stored, duration, language)
    combined: AssessmentResult | None = None
    recognized = []
    with TemporaryDirectory(prefix="loquor-assessment-") as directory:
        for index, chunk in enumerate(chunks):
            clip = Path(directory) / f"{index}.wav"
            clip.write_bytes(wav_clip(path, chunk.start, chunk.end))
            result = assessor.assess(clip, chunk.transcript)
            validate_words(result, word_tokens(chunk.transcript, language))
            if combined is None:
                combined = result.model_copy(deep=True)
                combined.words = []
                combined.transcript = transcript
            else:
                for field in ("model_version", "score_kind", "target_accent", "calibration"):
                    if getattr(result, field) != getattr(combined, field):
                        raise AssessmentError(
                            "processing_failed",
                            f"Assessment returned inconsistent {field} across chunks.",
                        )
            for source_row in result.words:
                row = source_row.model_copy(deep=True)
                row.position = len(combined.words)
                if row.start_ms is not None:
                    row.start_ms += chunk.start
                if row.end_ms is not None:
                    row.end_ms += chunk.start
                row.playback_start_ms = row.playback_end_ms = None
                for phone in row.phones:
                    phone.start_ms += chunk.start
                    phone.end_ms += chunk.start
                combined.words.append(row)
            if result.recognized_ipa:
                recognized.append(result.recognized_ipa)
            clip.unlink()
    assert combined is not None
    combined.model_version += "+segments-1"
    combined.recognized_ipa = " ".join(recognized) or None
    return combined
