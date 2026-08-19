"""M4 gate: repair metrics with REAL models on scripted disfluencies.

The fixture speaks "I I like, um, apples because, uh, they are, they are tasty":
2 fillers, 2 immediate repetitions.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


@pytest.fixture(scope="module")
def repair_result(tmp_path_factory: pytest.TempPathFactory) -> dict:  # type: ignore[type-arg]
    app = create_app(tmp_path_factory.mktemp("data"))  # real engines
    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
        rec = client.post(
            f"/api/sessions/{session_id}/recordings",
            files={"audio": ("r.wav", (FIXTURES / "repair.wav").read_bytes(), "audio/wav")},
            data={"capture_meta": json.dumps(GOOD_CAPTURE)},
        )
        assert rec.status_code == 201
        result: dict = client.get(f"/api/recordings/{rec.json()['id']}/speaking").json()  # type: ignore[type-arg]
        return result


def test_scripted_fillers_detected(repair_result: dict) -> None:  # type: ignore[type-arg]
    meta = json.loads((FIXTURES / "repair.json").read_text())
    assert repair_result["repair"]["filled_pauses"]["count"] == meta["expected_fillers"]


def test_scripted_repetitions_detected(repair_result: dict) -> None:  # type: ignore[type-arg]
    meta = json.loads((FIXTURES / "repair.json").read_text())
    assert repair_result["repair"]["repetitions"]["count"] == meta["expected_repetitions"]


def test_confidence_flags_present(repair_result: dict) -> None:  # type: ignore[type-arg]
    for metric in repair_result["repair"].values():
        assert metric["confidence"] in ("low", "medium")
        assert metric["caveat"]


def test_fillers_do_not_inflate_repetitions(repair_result: dict) -> None:  # type: ignore[type-arg]
    # "[UM]" between words must not be counted as a repeated word
    assert repair_result["repair"]["repetitions"]["count"] <= 3
