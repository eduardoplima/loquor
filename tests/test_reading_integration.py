"""M2 gate: the full Mode A pipeline with REAL models on a deliberately flawed reading.

Loads CrisperWhisper (MPS) and MMS_FA — the slowest tests in the suite (~30 s cold).
The fixture reads "the quick brown fox jumps over the lazy dog" with 'brown' skipped,
'very' inserted, and a 700 ms mid-reading hesitation.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"
META = json.loads((FIXTURES / "reading.json").read_text())
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


@pytest.fixture(scope="module")
def reading_result(tmp_path_factory: pytest.TempPathFactory) -> dict:  # type: ignore[type-arg]
    app = create_app(tmp_path_factory.mktemp("data"))  # real engines
    with TestClient(app) as client:
        text_id = client.post(
            "/api/texts", json={"title": "Fox", "body": META["reference"]}
        ).json()["id"]
        session_id = client.post(
            "/api/sessions", json={"mode": "read_aloud", "text_id": text_id}
        ).json()["id"]
        rec = client.post(
            f"/api/sessions/{session_id}/recordings",
            files={"audio": ("r.wav", (FIXTURES / "reading.wav").read_bytes(), "audio/wav")},
            data={"capture_meta": json.dumps(GOOD_CAPTURE)},
        )
        assert rec.status_code == 201
        result: dict = client.get(f"/api/recordings/{rec.json()['id']}/reading").json()  # type: ignore[type-arg]
        return result


def test_skipped_word_detected(reading_result: dict) -> None:  # type: ignore[type-arg]
    skips = [w["ref_word"] for w in reading_result["words"] if w["op"] == "skip"]
    assert META["skipped"] in skips


def test_inserted_word_detected(reading_result: dict) -> None:  # type: ignore[type-arg]
    inserts = [w["spoken_word"] for w in reading_result["words"] if w["op"] == "insert"]
    assert any(META["inserted"] in (w or "") for w in inserts)


def test_most_reference_words_match(reading_result: dict) -> None:  # type: ignore[type-arg]
    assert reading_result["summary"]["accuracy"] >= 0.7  # 8 of 9 expected


def test_hesitation_time_reflects_inserted_pause(reading_result: dict) -> None:  # type: ignore[type-arg]
    # 700 ms inserted mid-reading + 2x300 ms edges are all >= threshold
    assert reading_result["summary"]["hesitation_ms"] >= 600


def test_matched_words_have_playable_timings_and_confidence(reading_result: dict) -> None:  # type: ignore[type-arg]
    matched = [w for w in reading_result["words"] if w["op"] == "match"]
    assert matched
    for w in matched:
        assert w["start_ms"] is not None and w["end_ms"] > w["start_ms"]
        assert w["confidence"] is None or 0.0 <= w["confidence"] <= 1.0
    starts = [w["start_ms"] for w in matched]
    assert starts == sorted(starts)


def test_words_around_hesitation_do_not_overlap_it(reading_result: dict) -> None:  # type: ignore[type-arg]
    gap_start, gap_end = META["hesitation_ms"]
    mid = (gap_start + gap_end) / 2
    for w in reading_result["words"]:
        if w["start_ms"] is not None and w["end_ms"] is not None:
            assert not (w["start_ms"] < mid < w["end_ms"]), (
                f"word {w} spans the hesitation midpoint"
            )
