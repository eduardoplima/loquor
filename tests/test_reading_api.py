"""Mode A API flow: session bound to a text, upload triggers reading analysis."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app
from loquor.asr import TranscriptWord
from loquor.modea.align import AlignmentSpan

FIXTURE_WAV = Path(__file__).parent / "fixtures" / "speech_gaps.wav"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}

REFERENCE = "testing one two three four five six seven"


class FakeTranscriber:
    """Simulates reading with 'one' skipped and 'um' inserted."""

    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        words = ["testing", "two", "um", "three", "four", "five", "six", "seven"]
        return [TranscriptWord(w, i * 100, i * 100 + 90) for i, w in enumerate(words)]


class FakeAligner:
    def align(self, wav_path: Path, words: list[str]) -> list[AlignmentSpan]:
        return [AlignmentSpan(i * 100 + 5, i * 100 + 85, 0.9) for i in range(len(words))]


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    app = create_app(tmp_path, transcriber=FakeTranscriber(), aligner=FakeAligner())
    with TestClient(app) as c:
        yield c


def _make_reading_session(client: TestClient) -> tuple[int, int]:
    text_id = client.post("/api/texts", json={"title": "T", "body": REFERENCE}).json()["id"]
    session_id = client.post(
        "/api/sessions", json={"mode": "read_aloud", "text_id": text_id}
    ).json()["id"]
    return text_id, session_id


def _upload(client: TestClient, session_id: int) -> int:
    resp = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


def test_reading_session_requires_existing_text(client: TestClient) -> None:
    resp = client.post("/api/sessions", json={"mode": "read_aloud", "text_id": 999})
    assert resp.status_code == 404


def test_text_id_rejected_for_spontaneous(client: TestClient) -> None:
    text_id = client.post("/api/texts", json={"title": "T", "body": "x"}).json()["id"]
    resp = client.post("/api/sessions", json={"mode": "spontaneous", "text_id": text_id})
    assert resp.status_code == 422


def test_upload_produces_reading_analysis(client: TestClient) -> None:
    _, session_id = _make_reading_session(client)
    rec_id = _upload(client, session_id)

    body = client.get(f"/api/recordings/{rec_id}/reading").json()
    ops = [(w["op"], w["ref_word"] or w["spoken_word"]) for w in body["words"]]
    assert ("skip", "one") in ops
    assert ("insert", "um") in ops
    assert body["summary"]["accuracy"] == pytest.approx(7 / 8)
    assert body["summary"]["hesitation_ms"] >= 0
    assert body["reference"]["title"] == "T"
    # matched words carry aligner timing and confidence for playback + bands
    matched = [w for w in body["words"] if w["op"] == "match"]
    assert all(w["start_ms"] is not None and w["confidence"] == 0.9 for w in matched)


def test_reading_endpoint_is_mode_segregated(client: TestClient) -> None:
    session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    rec_id = _upload(client, session_id)
    assert client.get(f"/api/recordings/{rec_id}/reading").status_code == 409


def test_recording_audio_served_for_playback(client: TestClient) -> None:
    _, session_id = _make_reading_session(client)
    rec_id = _upload(client, session_id)
    resp = client.get(f"/api/recordings/{rec_id}/audio")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
