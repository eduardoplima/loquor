"""API surface for M0: sessions and recording upload."""

import io
import json
import math
import struct
import wave
from pathlib import Path

import pytest
from fakes import FakeAligner, FakeTranscriber
from fastapi.testclient import TestClient

from loquor.app import create_app

GOOD_CAPTURE = {
    "echoCancellation": False,
    "noiseSuppression": False,
    "autoGainControl": False,
    "sampleRate": 48000,
}


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    app = create_app(data_dir=tmp_path, transcriber=FakeTranscriber(), aligner=FakeAligner())
    with TestClient(app) as c:
        yield c


def _wav_bytes(seconds: float = 0.5, sample_rate: int = 48000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        n = int(sample_rate * seconds)
        w.writeframes(
            b"".join(
                struct.pack("<h", int(15000 * math.sin(2 * math.pi * 220 * i / sample_rate)))
                for i in range(n)
            )
        )
    return buf.getvalue()


def test_create_and_list_sessions(client: TestClient) -> None:
    resp = client.post("/api/sessions", json={"mode": "read_aloud"})
    assert resp.status_code == 201
    session_id = resp.json()["id"]

    listed = client.get("/api/sessions").json()
    assert [s["id"] for s in listed] == [session_id]
    assert listed[0]["mode"] == "read_aloud"
    assert listed[0]["pause_threshold_ms"] == 250  # default


def test_invalid_mode_rejected(client: TestClient) -> None:
    resp = client.post("/api/sessions", json={"mode": "overall"})
    assert resp.status_code == 422


def test_upload_recording_normalizes_and_persists(client: TestClient, tmp_path: Path) -> None:
    session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]

    resp = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", _wav_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["capture_verification"]["ok"] is True
    assert abs(body["duration_ms"] - 500) <= 5

    wav_path = Path(body["wav_path"])
    assert wav_path.is_file()
    with wave.open(str(wav_path), "rb") as w:
        assert w.getframerate() == 16000
        assert w.getnchannels() == 1


def test_upload_with_agc_enabled_is_flagged_but_kept(client: TestClient) -> None:
    session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    bad = dict(GOOD_CAPTURE, autoGainControl=True)

    resp = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", _wav_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(bad)},
    )
    assert resp.status_code == 201
    verification = resp.json()["capture_verification"]
    assert verification["ok"] is False
    assert any("autoGainControl" in p for p in verification["problems"])


def test_upload_to_missing_session_404s(client: TestClient) -> None:
    resp = client.post(
        "/api/sessions/999/recordings",
        files={"audio": ("rec.wav", _wav_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    )
    assert resp.status_code == 404


FIXTURE_WAV = Path(__file__).parent / "fixtures" / "speech_gaps.wav"


def test_upload_runs_acoustic_analysis(client: TestClient) -> None:
    session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    rec = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    ).json()

    resp = client.get(f"/api/recordings/{rec['id']}/analysis")
    assert resp.status_code == 200
    body = resp.json()
    # fixture: 3 phrases separated by 600/400 ms gaps plus 300 ms edges
    assert body["threshold_ms"] == 250  # session default
    assert 0.3 < body["phonation_time_ratio"] < 0.8
    assert body["pause_stats"]["count"] >= 2
    assert body["pause_stats"]["histogram"]
    assert body["intervals"][0]["kind"] == "silence"


def test_analysis_threshold_is_query_time(client: TestClient) -> None:
    session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    rec = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    ).json()

    at_250 = client.get(f"/api/recordings/{rec['id']}/analysis").json()
    at_500 = client.get(f"/api/recordings/{rec['id']}/analysis?threshold_ms=500").json()
    # the 400 ms gap disappears at a 500 ms threshold; no re-processing happened
    assert at_500["pause_stats"]["count"] < at_250["pause_stats"]["count"]


def test_analysis_404_for_unknown_recording(client: TestClient) -> None:
    assert client.get("/api/recordings/999/analysis").status_code == 404


def test_analysis_includes_acoustic_syllable_metrics(client: TestClient) -> None:
    session_id = client.post("/api/sessions", json={"mode": "read_aloud"}).json()["id"]
    rec = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    ).json()

    body = client.get(f"/api/recordings/{rec['id']}/analysis").json()
    assert 7 <= body["syllable_nuclei_count"] <= 13
    # articulation rate for normal speech: 2-8 nuclei per second of phonation
    assert 2.0 < body["articulation_rate_acoustic"] < 8.0
