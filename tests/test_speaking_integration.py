"""M3 gate: full Mode B pipeline with REAL models on the known-gap speech fixture.

The fixture speaks 10 syllables in 3 runs ("testing one two" | "three four five" |
"six seven") with 600/400 ms pauses between runs, total 4.18 s.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


@pytest.fixture(scope="module")
def speaking_result(tmp_path_factory: pytest.TempPathFactory) -> dict:  # type: ignore[type-arg]
    app = create_app(tmp_path_factory.mktemp("data"))  # real engines
    with TestClient(app) as client:
        prompt_id = client.post(
            "/api/prompts", json={"title": "Count", "body": "Count for me."}
        ).json()["id"]
        session_id = client.post(
            "/api/sessions", json={"mode": "spontaneous", "prompt_id": prompt_id}
        ).json()["id"]
        rec = client.post(
            f"/api/sessions/{session_id}/recordings",
            files={"audio": ("r.wav", (FIXTURES / "speech_gaps.wav").read_bytes(), "audio/wav")},
            data={"capture_meta": json.dumps(GOOD_CAPTURE)},
        )
        assert rec.status_code == 201
        result: dict = client.get(f"/api/recordings/{rec.json()['id']}/speaking").json()  # type: ignore[type-arg]
        return result


def test_transcript_captures_the_spoken_words(speaking_result: dict) -> None:  # type: ignore[type-arg]
    transcript = speaking_result["transcript"].lower()
    for word in ["testing", "three", "seven"]:
        assert word in transcript


def test_speech_rate_in_plausible_range(speaking_result: dict) -> None:  # type: ignore[type-arg]
    # ~10 syllables / 4.18 s ≈ 2.4; generous band for ASR/dict variation
    assert 1.5 <= speaking_result["metrics"]["speech_rate"] <= 4.0


def test_mean_length_of_run_reflects_three_runs(speaking_result: dict) -> None:  # type: ignore[type-arg]
    # 10 syllables in 3 pause-separated runs ≈ 3.3
    assert 2.0 <= speaking_result["metrics"]["mean_length_of_run"] <= 5.0


def test_pauses_detected_between_runs(speaking_result: dict) -> None:  # type: ignore[type-arg]
    assert speaking_result["pause_stats"]["count"] >= 2


def test_syllable_methods_recorded(speaking_result: dict) -> None:  # type: ignore[type-arg]
    methods = {w["syllable_method"] for w in speaking_result["words"]}
    assert methods <= {"cmudict", "rule", "none"}
    assert speaking_result["syllable_fallback_rate"] < 0.5


def test_word_timings_avoid_the_gaps(speaking_result: dict) -> None:  # type: ignore[type-arg]
    meta = json.loads((FIXTURES / "speech_gaps.json").read_text())
    for w in speaking_result["words"]:
        if w["start_ms"] is None:
            continue
        for gap_start, gap_end in meta["gaps_ms"]:
            mid = (gap_start + gap_end) / 2
            assert not (w["start_ms"] < mid < w["end_ms"]), f"{w} spans gap midpoint"
