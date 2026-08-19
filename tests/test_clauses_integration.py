"""M5 gate: mid- vs end-clause pause classification with REAL models on a fixture
with hand-labelled pause locations (see scripts/make_clause_fixture.py)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"
META = json.loads((FIXTURES / "clauses.json").read_text())
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


@pytest.fixture(scope="module")
def result(tmp_path_factory: pytest.TempPathFactory) -> dict:  # type: ignore[type-arg]
    app = create_app(tmp_path_factory.mktemp("data"))  # real engines
    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
        rec = client.post(
            f"/api/sessions/{session_id}/recordings",
            files={"audio": ("r.wav", (FIXTURES / "clauses.wav").read_bytes(), "audio/wav")},
            data={"capture_meta": json.dumps(GOOD_CAPTURE)},
        )
        assert rec.status_code == 201
        out: dict = client.get(f"/api/recordings/{rec.json()['id']}/speaking").json()  # type: ignore[type-arg]
        return out


def _location_of_gap(result: dict, gap_ms: list[int]) -> str:  # type: ignore[type-arg]
    mid = (gap_ms[0] + gap_ms[1]) / 2
    for p in result["pause_locations"]:
        if p["start_ms"] <= mid <= p["end_ms"]:
            return str(p["location"])
    raise AssertionError(f"no classified pause covers gap {gap_ms}")


def test_clause_boundary_pause_classified_end_clause(result: dict) -> None:  # type: ignore[type-arg]
    assert _location_of_gap(result, META["gaps_ms"][0]) == META["expected_locations"][0]


def test_mid_clause_pause_classified_mid_clause(result: dict) -> None:  # type: ignore[type-arg]
    assert _location_of_gap(result, META["gaps_ms"][1]) == META["expected_locations"][1]


def test_rates_reported_separately(result: dict) -> None:  # type: ignore[type-arg]
    b = result["breakdown"]
    assert b["mid_clause_pause_count"] >= 1
    assert b["end_clause_pause_count"] >= 1
    assert b["caveat"]


def test_edge_silences_not_pooled_into_either_rate(result: dict) -> None:  # type: ignore[type-arg]
    locations = [p["location"] for p in result["pause_locations"]]
    assert locations.count("edge") >= 2
    counted = (
        result["breakdown"]["mid_clause_pause_count"]
        + result["breakdown"]["end_clause_pause_count"]
    )
    assert counted == len(locations) - locations.count("edge")
