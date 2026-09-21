"""The steps every recording goes through, whichever mode it belongs to."""

from pathlib import Path

from loquor import db
from loquor.ingest import ingest_recording

FIXTURE_WAV = Path(__file__).parent / "fixtures" / "speech_gaps.wav"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


def test_ingest_stores_a_normalised_recording_with_its_intervals(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "loquor.db")
    session_id = db.create_session(conn, "spontaneous", 250)

    ingested = ingest_recording(
        conn, tmp_path, session_id, FIXTURE_WAV.read_bytes(), GOOD_CAPTURE
    )

    recording = db.get_recording(conn, ingested.recording_id)
    assert recording is not None
    assert recording.session_id == session_id
    assert recording.sample_rate == 16000
    assert Path(recording.wav_path) == ingested.wav_path and ingested.wav_path.exists()
    assert ingested.duration_ms == recording.duration_ms > 0
    stored = db.get_intervals(conn, ingested.recording_id)
    assert stored == ingested.intervals
    assert {i.kind for i in stored} == {"speech", "silence"}
    assert ingested.verification.ok


def test_ingest_leaves_syllable_nuclei_to_the_caller(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "loquor.db")
    session_id = db.create_session(conn, "spontaneous", 250)
    ingested = ingest_recording(
        conn, tmp_path, session_id, FIXTURE_WAV.read_bytes(), GOOD_CAPTURE
    )
    assert db.get_nuclei(conn, ingested.recording_id) == []


def test_ingest_records_capture_problems_alongside_the_settings(tmp_path: Path) -> None:
    import json

    conn = db.connect(tmp_path / "loquor.db")
    session_id = db.create_session(conn, "spontaneous", 250)
    bad = {**GOOD_CAPTURE, "autoGainControl": True}
    ingested = ingest_recording(conn, tmp_path, session_id, FIXTURE_WAV.read_bytes(), bad)
    assert not ingested.verification.ok
    recording = db.get_recording(conn, ingested.recording_id)
    assert recording is not None and recording.capture_meta is not None
    meta = json.loads(recording.capture_meta)
    assert meta["settings"] == bad
    assert meta["verification"]["ok"] is False
