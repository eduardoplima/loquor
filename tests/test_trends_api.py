"""M6: per-metric time series, strictly segregated by mode at the query layer."""

import json
from pathlib import Path

import pytest
from fakes import FakeAligner, FakeAnnotator, FakeTranscriber
from fastapi.testclient import TestClient

from loquor.app import create_app

FIXTURE_WAV = Path(__file__).parent / "fixtures" / "speech_gaps.wav"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}

# Metrics that must NEVER appear on the other mode's axis
MODE_B_ONLY = {"speech_rate", "mean_length_of_run", "mid_clause_pause_rate_per_min",
               "filled_pauses_per_min"}
MODE_A_ONLY = {"accuracy"}


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    app = create_app(
        tmp_path,
        transcriber=FakeTranscriber(),
        aligner=FakeAligner(),
        clause_annotator=FakeAnnotator(),
    )
    with TestClient(app) as c:
        yield c


def _record(client: TestClient, mode: str, **session_extra: object) -> int:
    session_id = client.post("/api/sessions", json={"mode": mode, **session_extra}).json()["id"]
    resp = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("r.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


def _seed_both_modes(client: TestClient) -> tuple[list[int], list[int]]:
    text_id = client.post(
        "/api/texts", json={"title": "T", "body": "hello world"}
    ).json()["id"]
    a = [_record(client, "read_aloud", text_id=text_id) for _ in range(2)]
    b = [_record(client, "spontaneous") for _ in range(3)]
    return a, b


def test_spontaneous_trends_series(client: TestClient) -> None:
    _, b = _seed_both_modes(client)
    body = client.get("/api/trends/spontaneous").json()
    assert body["mode"] == "spontaneous"
    series = body["series"]
    for name in MODE_B_ONLY:
        assert name in series, f"missing series {name}"
        assert len(series[name]) == 3
    # points carry recording ids from mode B sessions only
    ids = {p["recording_id"] for p in series["speech_rate"]}
    assert ids == set(b)


def test_read_aloud_trends_series(client: TestClient) -> None:
    a, _ = _seed_both_modes(client)
    body = client.get("/api/trends/read_aloud").json()
    series = body["series"]
    assert "accuracy" in series
    assert "articulation_rate_acoustic" in series
    ids = {p["recording_id"] for p in series["accuracy"]}
    assert ids == set(a)


def test_modes_never_share_an_axis(client: TestClient) -> None:
    _seed_both_modes(client)
    a_series = set(client.get("/api/trends/read_aloud").json()["series"])
    b_series = set(client.get("/api/trends/spontaneous").json()["series"])
    assert not (MODE_B_ONLY & a_series), "utterance-fluency metrics leaked into Mode A"
    assert not (MODE_A_ONLY & b_series), "reading metrics leaked into Mode B"


def test_invalid_mode_rejected(client: TestClient) -> None:
    assert client.get("/api/trends/overall").status_code == 422


def test_threshold_recompute_across_history(client: TestClient) -> None:
    _seed_both_modes(client)
    at_250 = client.get("/api/trends/spontaneous").json()["series"]["pause_count"]
    at_700 = client.get("/api/trends/spontaneous?threshold_ms=700").json()["series"]["pause_count"]
    # the fixture has 600/400 ms gaps: a 700 ms threshold drops them without re-processing
    assert all(
        high["value"] < low["value"] for high, low in zip(at_700, at_250, strict=True)
    )


def test_points_ordered_by_session_time(client: TestClient) -> None:
    _seed_both_modes(client)
    points = client.get("/api/trends/spontaneous").json()["series"]["speech_rate"]
    times = [p["created_at"] for p in points]
    assert times == sorted(times)


# --- third mode: dialogue is walled off from the drill endpoints -------------------------


def _dialogue_recording_with_words(client: TestClient) -> int:
    """A dialogue-session recording carrying transcript words, written straight to the DB:
    the drill API refuses to create one, which is the point."""
    from loquor import db
    from loquor.modeb.pipeline import SpokenWord
    from loquor.models import Interval

    conn = client.app.state.db  # type: ignore[attr-defined]
    session_id = conn.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, game_status)"
        " VALUES ('dialogue', 250, '2026-01-01T00:00:00+00:00', 'ongoing')"
    ).lastrowid
    rid = db.create_recording(conn, session_id, "turn.wav", 16000, 3000, None)
    db.replace_intervals(conn, rid, [Interval("speech", 0, 3000)])
    db.replace_transcript_words(
        conn, rid, [SpokenWord(0, "hello", 100, 400, 2, "cmudict"),
                    SpokenWord(1, "there", 500, 900, 1, "cmudict")]
    )
    return rid


def test_dialogue_recordings_never_appear_in_drill_trends(client: TestClient) -> None:
    a, b = _seed_both_modes(client)
    dialogue_rid = _dialogue_recording_with_words(client)
    for mode, expected in (("read_aloud", set(a)), ("spontaneous", set(b))):
        series = client.get(f"/api/trends/{mode}").json()["series"]
        ids = {p["recording_id"] for points in series.values() for p in points}
        assert dialogue_rid not in ids
        assert ids == expected


def test_drill_trends_endpoint_rejects_dialogue(client: TestClient) -> None:
    _dialogue_recording_with_words(client)
    assert client.get("/api/trends/dialogue").status_code == 422


def test_drill_session_endpoint_cannot_create_a_dialogue_session(client: TestClient) -> None:
    assert client.post("/api/sessions", json={"mode": "dialogue"}).status_code == 422


def test_drill_upload_endpoint_refuses_a_dialogue_session(client: TestClient) -> None:
    conn = client.app.state.db  # type: ignore[attr-defined]
    session_id = conn.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, game_status)"
        " VALUES ('dialogue', 250, 't', 'ongoing')"
    ).lastrowid
    resp = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("r.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    )
    assert resp.status_code == 409
    assert conn.execute("SELECT count(*) FROM recordings").fetchone()[0] == 0
