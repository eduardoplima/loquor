"""Mode B API flow: prompt library, session binding, speaking analysis."""

import json
from pathlib import Path

import pytest
from fakes import FakeAligner, FakeAnnotator, FakeTranscriber
from fastapi.testclient import TestClient

from loquor.app import create_app

FIXTURE_WAV = Path(__file__).parent / "fixtures" / "speech_gaps.wav"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    words = [
        ("I", 350, 450),
        ("like", 500, 800),
        ("apples", 850, 1250),
        ("because", 1950, 2400),
        ("[UM]", 2450, 2600),
        ("they", 2650, 2800),
        ("are", 2810, 2950),
        ("they", 2960, 3100),
        ("are", 3110, 3250),
        ("tasty", 3300, 3700),
    ]
    app = create_app(
        tmp_path,
        transcriber=FakeTranscriber(words),
        aligner=FakeAligner([(s, e, 0.9) for _, s, e in words]),
        clause_annotator=FakeAnnotator(),
    )
    with TestClient(app) as c:
        yield c


def _upload_spontaneous(client: TestClient, prompt_id: int | None = None) -> int:
    payload: dict[str, object] = {"mode": "spontaneous"}
    if prompt_id is not None:
        payload["prompt_id"] = prompt_id
    session_id = client.post("/api/sessions", json=payload).json()["id"]
    resp = client.post(
        f"/api/sessions/{session_id}/recordings",
        files={"audio": ("rec.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
        data={"capture_meta": json.dumps(GOOD_CAPTURE)},
    )
    assert resp.status_code == 201
    return int(resp.json()["id"])


class TestPromptLibrary:
    def test_create_list_delete(self, client: TestClient) -> None:
        resp = client.post(
            "/api/prompts", json={"title": "Hometown", "body": "Describe your hometown."}
        )
        assert resp.status_code == 201
        pid = resp.json()["id"]
        assert [p["title"] for p in client.get("/api/prompts").json()] == ["Hometown"]
        assert client.delete(f"/api/prompts/{pid}").status_code == 204

    def test_prompt_only_for_spontaneous(self, client: TestClient) -> None:
        pid = client.post("/api/prompts", json={"title": "P", "body": "Q?"}).json()["id"]
        resp = client.post("/api/sessions", json={"mode": "read_aloud", "prompt_id": pid})
        assert resp.status_code == 422

    def test_session_requires_existing_prompt(self, client: TestClient) -> None:
        resp = client.post("/api/sessions", json={"mode": "spontaneous", "prompt_id": 99})
        assert resp.status_code == 404


class TestSpeakingAnalysis:
    def test_upload_produces_speaking_analysis(self, client: TestClient) -> None:
        rec_id = _upload_spontaneous(client)
        body = client.get(f"/api/recordings/{rec_id}/speaking").json()

        assert body["transcript"] == "I like apples because [UM] they are they are tasty"
        words = body["words"]
        assert len(words) == 10
        assert all(w["syllables"] >= 1 for w in words)
        assert words[2]["syllable_method"] == "cmudict"

        m = body["metrics"]
        assert m["speech_rate"] > 0
        assert m["articulation_rate_text"] is not None
        assert m["mean_length_of_run"] is not None
        assert m["phonation_time_ratio"] > 0
        assert 0.0 <= body["syllable_fallback_rate"] <= 1.0
        assert body["pause_stats"]["count"] >= 2
        assert body["intervals"]  # timeline data

    def test_speaking_endpoint_is_mode_segregated(self, client: TestClient) -> None:
        text_id = client.post("/api/texts", json={"title": "T", "body": "a b"}).json()["id"]
        session_id = client.post(
            "/api/sessions", json={"mode": "read_aloud", "text_id": text_id}
        ).json()["id"]
        resp = client.post(
            f"/api/sessions/{session_id}/recordings",
            files={"audio": ("rec.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
            data={"capture_meta": json.dumps(GOOD_CAPTURE)},
        )
        rec_id = resp.json()["id"]
        assert client.get(f"/api/recordings/{rec_id}/speaking").status_code == 409

    def test_prompt_echoed_in_analysis(self, client: TestClient) -> None:
        pid = client.post("/api/prompts", json={"title": "P", "body": "Why apples?"}).json()["id"]
        rec_id = _upload_spontaneous(client, prompt_id=pid)
        body = client.get(f"/api/recordings/{rec_id}/speaking").json()
        assert body["prompt"]["body"] == "Why apples?"


class TestRepairMetrics:
    def test_repair_section_with_confidence_flags(self, client: TestClient) -> None:
        rec_id = _upload_spontaneous(client)
        body = client.get(f"/api/recordings/{rec_id}/speaking").json()
        r = body["repair"]

        assert r["filled_pauses"]["count"] == 1
        assert r["filled_pauses"]["per_minute"] > 0
        assert r["filled_pauses"]["confidence"] in ("low", "medium")
        assert "acoustic_candidates" in r["filled_pauses"]

        assert r["repetitions"]["count"] == 1
        assert r["repetitions"]["confidence"] == "medium"

        assert r["false_starts"]["count"] == 0
        assert r["false_starts"]["confidence"] == "low"

        # every repair metric explains itself (trap #4)
        for metric in r.values():
            assert metric["caveat"]


class TestPauseLocations:
    def test_pauses_classified_and_rates_never_pooled(self, client: TestClient) -> None:
        rec_id = _upload_spontaneous(client)
        body = client.get(f"/api/recordings/{rec_id}/speaking").json()

        locs = body["pause_locations"]
        by_loc: dict[str, list[dict[str, object]]] = {}
        for p in locs:
            by_loc.setdefault(p["location"], []).append(p)
        # fixture gap 1298-1898 falls after 'because'-clause boundary (fake marks
        # word 3 as clause start -> gap 2 boundary); gap 2792-3192 is mid-clause
        assert len(by_loc.get("end_clause", [])) == 1
        assert len(by_loc.get("mid_clause", [])) == 1
        assert len(by_loc.get("edge", [])) == 2

        b = body["breakdown"]
        assert b["mid_clause_pause_count"] == 1
        assert b["end_clause_pause_count"] == 1
        assert b["mid_clause_pause_rate_per_min"] > 0
        assert b["end_clause_pause_rate_per_min"] > 0
        assert "pooled" not in b  # there is no combined number
        assert b["caveat"]
