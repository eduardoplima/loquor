import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor import db
from loquor.app import create_app
from loquor.modeb.pipeline import SpokenWord
from loquor.pronunciation.models import AssessmentResult, PhoneAssessment, WordAssessment
from loquor.pronunciation.segmented import AssessmentError, assess_recording, plan_chunks
from loquor.pronunciation.words import assessment_words


def wav(path: Path, duration: int) -> Path:
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(duration * 32))
    return path


def stored(duration: int, count: int = 60) -> list[SpokenWord]:
    step = duration // count
    return [SpokenWord(i, "hello", i * step + 100, i * step + 400, 2, "rule")
            for i in range(count)]


class FakeScorer:
    def __init__(self, fail_at: int = -1) -> None:
        self.paths: list[Path] = []
        self.fail_at = fail_at

    def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
        self.paths.append(wav_path)
        if len(self.paths) == self.fail_at:
            raise RuntimeError("inference failed")
        with wave.open(str(wav_path), "rb") as audio:
            assert .25 <= audio.getnframes() / audio.getframerate() <= 30
        return AssessmentResult(model_version="fake", transcript=transcript, words=[
            WordAssessment(position=i, word=word, start_ms=10, end_ms=100,
                           score=80, status="experimental", phones=[PhoneAssessment(
                               phone="a", ipa="a", start_ms=10, end_ms=100,
                               score=80, error_probability=.2, gop=-1)])
            if i else WordAssessment(position=i, word=word, reason="Not reliable.")
            for i, word in enumerate(assessment_words(transcript, "en"))])


@pytest.mark.parametrize("duration", [30000, 45000, 300000])
def test_segments_offsets_and_cleanup(tmp_path: Path, duration: int) -> None:
    path = wav(tmp_path / "original.wav", duration)
    words = stored(duration)
    transcript = " ".join(w.text for w in words)
    scorer = FakeScorer()
    result = assess_recording(scorer, path, transcript, words, "en")
    assert [w.position for w in result.words] == list(range(60))
    assert [w.word for w in result.words] == [w.text for w in words]
    assert result.transcript == transcript
    assert path.exists()
    if duration == 30000:
        assert scorer.paths == [path]
        assert result.model_version == "fake"
        return
    chunks = plan_chunks(transcript, words, duration, "en")
    assert result.model_version == "fake+segments-1"
    assert len(scorer.paths) == len(chunks)
    assert all(not p.exists() and not p.parent.exists() for p in scorer.paths)
    cursor = 0
    for chunk in chunks:
        first, second = result.words[cursor:cursor + 2]
        assert first.score is None and first.reason == "Not reliable."
        assert second.start_ms == second.phones[0].start_ms == chunk.start + 10
        assert second.end_ms == second.phones[0].end_ms == chunk.start + 100
        cursor += len(chunk.transcript.split())


def test_word_and_character_limits() -> None:
    words = [SpokenWord(i, "hello", i * 100 + 50, i * 100 + 100, 1, "rule")
             for i in range(151)]
    chunks = plan_chunks(" ".join(w.text for w in words), words, 20000, "en")
    assert len(chunks) == 2
    assert sum(len(c.transcript.split()) for c in chunks) == 151
    assert all(len(c.transcript.split()) <= 150 and c.end - c.start >= 250 for c in chunks)
    long_words = [SpokenWord(i, "a" * 3000, i * 1000 + 100, i * 1000 + 500, 1, "rule")
                  for i in range(2)]
    chunks = plan_chunks(" ".join(w.text for w in long_words), long_words, 3000, "en")
    assert len(chunks) == 2 and all(len(c.transcript) <= 5000 for c in chunks)


def test_contraction_fragment_and_overlapping_punctuation() -> None:
    words = [SpokenWord(i, word, start, end, 1, "rule") for i, (word, start, end) in enumerate([
        ("m-", 100, 150), ("m-", 200, 250), ("entendez", 250, 700),
        ("?", 600, 700), ("oui", 35000, 35500)])]
    chunks = plan_chunks("m- m- entendez ? oui", words, 45000, "fr")
    assert [c.transcript for c in chunks] == ["m- m'entendez", "oui"]
    assert chunks[0].end < chunks[1].start


@pytest.mark.parametrize("problem", ["edited", "missing", "overlap", "empty"])
def test_unreliable_timestamps_rejected(problem: str) -> None:
    words = stored(45000)
    transcript = " ".join(w.text for w in words)
    if problem == "edited":
        transcript += " goodbye"
    elif problem == "missing":
        words[0] = SpokenWord(0, "hello", None, None, 1, "rule")
    elif problem == "overlap":
        words[1] = SpokenWord(1, "hello", 200, 500, 1, "rule")
    else:
        words, transcript = [], ""
    with pytest.raises(AssessmentError) as error:
        plan_chunks(transcript, words, 45000, "en")
    assert error.value.code == "alignment_unavailable"


@pytest.mark.parametrize("failure", [
    "inference", "words", "model_version", "score_kind", "target_accent", "calibration",
])
def test_failed_chunk_preserves_saved_assessment(tmp_path: Path, failure: str) -> None:
    class InconsistentScorer(FakeScorer):
        def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
            result = super().assess(wav_path, transcript)
            if len(self.paths) == 2:
                if failure == "words":
                    result.words[0].word = "unexpected"
                elif failure != "inference":
                    # model_copy deliberately bypasses schema validation to simulate
                    # an assessor returning a different/future calibration contract.
                    result = result.model_copy(update={failure: {
                        "model_version": "different-model",
                        "score_kind": "phoneme_similarity",
                        "target_accent": "fr-FR",
                        "calibration": "calibrated",
                    }[failure]})
            return result

    path = wav(tmp_path / "original.wav", 45000)
    scorer = InconsistentScorer(fail_at=2 if failure == "inference" else -1)
    app = create_app(tmp_path, pronunciation_assessor=scorer)
    with TestClient(app) as client:
        conn = app.state.db
        session = db.create_session(conn, "spontaneous", 250)
        recording = db.create_recording(conn, session, str(path), 16000, 45000, None)
        db.replace_transcript_words(conn, recording, stored(45000))
        previous = AssessmentResult(model_version="old", transcript="hello", words=[]).model_dump()
        db.save_pronunciation_assessment(conn, recording, previous)
        conn.commit()
        response = client.post(f"/api/recordings/{recording}/pronunciation")
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "processing_failed"
        assert db.get_latest_pronunciation_assessment(conn, recording) == previous
        assert all(not p.exists() and not p.parent.exists() for p in scorer.paths)
        assert path.exists()


@pytest.mark.parametrize("duration", [30000, 45000])
@pytest.mark.parametrize("problem", ["wrong", "missing", "extra", "reordered"])
def test_unexpected_returned_words_rejected(
    tmp_path: Path, duration: int, problem: str,
) -> None:
    class IncorrectScorer(FakeScorer):
        def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
            result = super().assess(wav_path, transcript)
            if problem == "wrong":
                result.words[0].word = "unexpected"
            elif problem == "missing":
                result.words.pop()
            elif problem == "extra":
                result.words.append(result.words[0].model_copy(deep=True))
            else:
                result.words.reverse()
            return result

    path = wav(tmp_path / "original.wav", duration)
    words = stored(duration)
    words[0] = SpokenWord(0, "goodbye", 100, 400, 2, "rule")
    transcript = " ".join(w.text for w in words)
    scorer = IncorrectScorer()
    with pytest.raises(AssessmentError, match="unexpected word sequence") as error:
        assess_recording(scorer, path, transcript, words, "en")
    assert error.value.code == "processing_failed"
    assert path.exists()
    if duration > 30000:
        assert all(not p.exists() and not p.parent.exists() for p in scorer.paths)


@pytest.mark.parametrize("fail_at", [-1, 2])
def test_segment_merge_never_mutates_assessor_results(tmp_path: Path, fail_at: int) -> None:
    class RetainingScorer(FakeScorer):
        def __init__(self) -> None:
            super().__init__(fail_at=fail_at)
            self.results: list[AssessmentResult] = []
            self.snapshots: list[AssessmentResult] = []

        def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
            result = super().assess(wav_path, transcript)
            result.recognized_ipa = "a"
            for row in result.words:
                row.playback_start_ms, row.playback_end_ms = 5, 110
                row.expected_phones = ["a"]
                row.heard_phones = ["a"]
                row.pronunciation_variants = ["a"]
            self.results.append(result)
            self.snapshots.append(result.model_copy(deep=True))
            return result

    path = wav(tmp_path / "original.wav", 45000)
    words = stored(45000)
    transcript = " ".join(w.text for w in words)
    scorer = RetainingScorer()
    if fail_at == 2:
        with pytest.raises(RuntimeError, match="inference failed"):
            assess_recording(scorer, path, transcript, words, "en")
    else:
        result = assess_recording(scorer, path, transcript, words, "en")
        assert result.recognized_ipa == " ".join("a" for _ in scorer.results)
        assert all(w.playback_start_ms is None and w.playback_end_ms is None
                   for w in result.words)
        originals = [row for item in scorer.results for row in item.words]
        for merged, original in zip(result.words, originals, strict=True):
            assert merged is not original
            assert merged.phones is not original.phones
            if merged.phones:
                assert merged.phones[0] is not original.phones[0]
            for field in ("expected_phones", "heard_phones", "pronunciation_variants"):
                assert getattr(merged, field) == getattr(original, field)
                assert getattr(merged, field) is not getattr(original, field)
    assert scorer.results == scorer.snapshots
    assert all(not p.exists() and not p.parent.exists() for p in scorer.paths)
    assert path.exists()


def test_recording_limit(tmp_path: Path) -> None:
    path = wav(tmp_path / "too-long.wav", 300001)
    with pytest.raises(AssessmentError) as error:
        assess_recording(FakeScorer(), path, "hello", [], "en")
    assert error.value.code == "invalid_duration"
