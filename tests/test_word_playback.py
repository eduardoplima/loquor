import io
import shutil
import wave
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app
from loquor.pronunciation.playback import pronounce_word


@pytest.mark.parametrize("word", ["", "two words", "m-", "--help", "a" * 101, "<script>"])
def test_reject_invalid_word(word: str) -> None:
    with pytest.raises(ValueError):
        pronounce_word(word, "fr")


def test_reference_api_passes_whole_contraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    synthesize = Mock(return_value=b"RIFFtest")
    monkeypatch.setattr("loquor.pronunciation.playback.pronounce_word", synthesize)
    with TestClient(create_app(tmp_path)) as client:
        response = client.get("/api/pronunciation/reference",
                              params={"word": "m’entendez", "language": "fr"})
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/wav"
        synthesize.assert_called_once_with("m’entendez", "fr")
        assert client.get("/api/pronunciation/reference",
                          params={"word": "hello", "language": "invalid"}).status_code == 422


def test_missing_voice_dependency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("loquor.pronunciation.playback.shutil.which", lambda _: None)
    with TestClient(create_app(tmp_path)) as client:
        response = client.get("/api/pronunciation/reference",
                              params={"word": "bonjour", "language": "fr"})
        assert response.status_code == 503
        assert "espeak-ng" in response.json()["detail"]


@pytest.mark.skipif(shutil.which("espeak-ng") is None, reason="eSpeak NG not installed")
@pytest.mark.parametrize(("word", "language"), [("m’entendez", "fr"), ("hello", "en")])
def test_real_voice_generates_playable_wav(word: str, language: str) -> None:
    from typing import cast

    from loquor.models import Language

    data = pronounce_word(word, cast(Language, language))
    with wave.open(io.BytesIO(data), "rb") as audio:
        assert audio.getnframes() > 1000
        assert audio.getnchannels() == 1
        assert audio.getsampwidth() == 2


def test_clip_samples_and_bounds(tmp_path: Path) -> None:
    import struct

    from loquor.pronunciation.clips import wav_clip

    path = tmp_path / "original.wav"
    samples = struct.pack("<1000h", *range(1000))
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
        audio.writeframes(samples)
    original = path.read_bytes()
    with wave.open(io.BytesIO(wav_clip(path, 40, 200)), "rb") as clip:
        assert clip.getnframes() == 160
        assert clip.readframes(160) == samples[80:400]
    assert path.read_bytes() == original
    for start, end in [(-1, 20), (20, 20), (30, 20), (0, 1001)]:
        with pytest.raises(ValueError):
            wav_clip(path, start, end)


def test_occurrences_contractions_and_margins() -> None:
    from loquor.modeb.pipeline import SpokenWord
    from loquor.pronunciation.clips import attach_playback
    from loquor.pronunciation.models import AssessmentResult, WordAssessment

    stored = [SpokenWord(i, word, start, end, 1, "rule") for i, (word, start, end)
              in enumerate([("m-", 0, 100), ("m-", 150, 200), ("entendez", 200, 600),
                            ("oui", 630, 700), ("oui", 900, 1000)])]
    result = AssessmentResult(model_version="test", target_accent="fr-FR",
                              transcript="m- m’entendez oui oui",
                              words=[WordAssessment(position=i, word=w) for i, w in
                                     enumerate(["m-", "m’entendez", "oui", "oui"])])
    attach_playback(result, stored, 1000)
    assert [(w.playback_start_ms, w.playback_end_ms) for w in result.words] == [
        (0, 150), (100, 630), (600, 760), (840, 1000)]
    assert result.words[1].start_ms is None  # scoring timestamps are independent
    result.transcript = "m’entendez oui oui"
    attach_playback(result, stored, 1000)
    assert all(w.playback_start_ms is None for w in result.words)


def test_missing_timestamps_disable_affected_words() -> None:
    from loquor.modeb.pipeline import SpokenWord
    from loquor.pronunciation.clips import attach_playback
    from loquor.pronunciation.models import AssessmentResult, WordAssessment

    result = AssessmentResult(model_version="test", transcript="bonjour oui",
                              words=[WordAssessment(position=i, word=w)
                                     for i, w in enumerate(["bonjour", "oui"])])
    stored = [SpokenWord(0, "bonjour", None, None, 1, "rule"),
              SpokenWord(1, "oui", 300, 500, 1, "rule")]
    attach_playback(result, stored, 600)
    assert all(w.playback_start_ms is None for w in result.words)


def test_saved_assessment_derives_clips_without_rescoring(tmp_path: Path) -> None:
    from loquor import db
    from loquor.modeb.pipeline import SpokenWord
    from loquor.pronunciation.models import AssessmentResult, WordAssessment

    path = tmp_path / "recording.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(2000))
    app = create_app(tmp_path)
    with TestClient(app):
        conn = app.state.db
        session = db.create_session(conn, "spontaneous", 250, language="fr")
        recording = db.create_recording(conn, session, str(path), 1000, 1000, None)
        db.replace_transcript_words(conn, recording, [
            SpokenWord(0, "bonjour", 100, 500, 2, "rule")])
        legacy = AssessmentResult(model_version="old", transcript="bonjour", words=[
            WordAssessment(position=0, word="bonjour")]).model_dump()
        for row in legacy["words"]:
            del row["playback_start_ms"], row["playback_end_ms"]
        db.save_pronunciation_assessment(conn, recording, legacy)
        conn.commit()
    with TestClient(create_app(tmp_path)) as client:
        row = client.get(f"/api/recordings/{recording}/pronunciation").json()["words"][0]
        assert (row["playback_start_ms"], row["playback_end_ms"]) == (40, 560)
        url = f"/api/recordings/{recording}/audio/clip"
        clip = client.get(url, params={"start_ms": 40, "end_ms": 560})
        assert clip.status_code == 200
        assert clip.headers["content-type"] == "audio/wav"
        with wave.open(io.BytesIO(clip.content), "rb") as audio:
            assert audio.getnframes() == 520
        invalid: list[dict[str, str | int]] = [
            {}, {"start_ms": "bad", "end_ms": 500}, {"start_ms": 0, "end_ms": 1001}]
        for params in invalid:
            assert client.get(url, params=params).status_code == 422
        assert client.get("/api/recordings/999/audio/clip?start_ms=0&end_ms=10").status_code == 404


def test_duration_uses_actual_frames(tmp_path: Path) -> None:
    from loquor.pronunciation.clips import wav_clip, wav_duration_ms

    path = tmp_path / "fractional.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setparams((2, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(15999 * 4))
    assert wav_duration_ms(path) == 999
    with wave.open(io.BytesIO(wav_clip(path, 900, 999)), "rb") as audio:
        assert audio.getnchannels() == 2
        assert audio.getnframes() == 1584


def test_standalone_punctuation_does_not_block_contraction_or_next_word() -> None:
    from loquor.modeb.pipeline import SpokenWord
    from loquor.pronunciation.clips import attach_playback
    from loquor.pronunciation.models import AssessmentResult, WordAssessment

    # Session 4's ASR emitted a question mark overlapping the end of entendez.
    stored = [SpokenWord(i, word, start, end, 1, "rule") for i, (word, start, end)
              in enumerate([("m-", 6105, 6125), ("m-", 6145, 6165),
                            ("entendez", 6245, 6826), ("?", 6720, 6820),
                            ("Ça", 8868, 8888), ("c'est", 9048, 9248),
                            (".", None, None)])]
    result = AssessmentResult(model_version="test", target_accent="fr-FR",
                              transcript="m- m- entendez ? Ça c'est .",
                              words=[WordAssessment(position=i, word=word) for i, word in
                                     enumerate(["m-", "m'entendez", "Ça", "c'est"])])
    attach_playback(result, stored, 10000)
    assert [(w.playback_start_ms, w.playback_end_ms) for w in result.words] == [
        (6045, 6145), (6125, 6886), (8808, 8948), (8988, 9308)]
    result.transcript = "m- m- entendez ? Ça va ."
    attach_playback(result, stored, 10000)
    assert all(w.playback_start_ms is None for w in result.words)
