import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeLexiconAssessor, FakePronunciationAssessor, FakeSynthesizer, wav_bytes
from fastapi.testclient import TestClient

from loquor.app import create_app
from loquor.pronunciation.models import ModelsUnavailable

FIXTURE = Path(__file__).parent / "fixtures" / "jurix"
GOOD = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False,
        "sampleRate": 48000}
SHARED = "9df720c4289b"  # "Good morning, everyone." in talk, pitch-1 and pitch-3
TERM = "b4d026739616"  # threshold


class UnavailableSynthesizer(FakeSynthesizer):
    def unavailable_reason(self) -> str | None:
        return "no voices here"


class MissingModels:
    def assess(self, wav_path: Path, transcript: str) -> Any:
        raise ModelsUnavailable("Pronunciation models are not installed.")


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    target = tmp_path / "jurix"
    shutil.copytree(FIXTURE, target)
    return target


def make_client(
    tmp_path: Path,
    jurix_dir: Path | None,
    assessor: Any = None,
    synthesizer: Any = None,
) -> TestClient:
    app = create_app(
        tmp_path / "data",
        pronunciation_assessor=assessor if assessor is not None else FakePronunciationAssessor(),
        synthesizer=synthesizer if synthesizer is not None else FakeSynthesizer(),
        jurix_dir=jurix_dir,
    )
    return TestClient(app)


def attempt(client: TestClient, item_id: str, audio: bytes | None = None,
            meta: Any = GOOD) -> Any:
    return client.post(
        f"/api/jurix/items/{item_id}/attempts",
        files={"audio": ("a.wav", audio if audio is not None else wav_bytes(1.0), "audio/wav")},
        data={"capture_meta": meta if isinstance(meta, str) else json.dumps(meta)},
    )


def by_id(content: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for it in content["items"]:
        out.setdefault(it["id"], []).append(it)
    return out


# content


def test_content_when_unconfigured(tmp_path: Path) -> None:
    with make_client(tmp_path, None) as client:
        body = client.get("/api/jurix/content").json()
        assert body == {"configured": False, "lint_errors": [], "scripts": [], "items": []}
        assert client.get("/api/jurix/weak-words").json() == {"words": []}
        assert attempt(client, TERM).status_code == 404


def test_content_with_lint_errors(tmp_path: Path, content_dir: Path) -> None:
    with (content_dir / "terms.tsv").open("a", encoding="utf-8") as f:
        f.write("zzqxj\tnames\t\n")
    with make_client(tmp_path, content_dir) as client:
        body = client.get("/api/jurix/content").json()
        assert body["configured"] is True and body["items"] == []
        assert any("zzqxj" in e["tokens"] for e in body["lint_errors"])
        assert set(body["lint_errors"][0]) == {"kind", "file", "item", "tokens", "message"}
        r = attempt(client, SHARED)
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "lint_errors"
        assert r.json()["detail"]["lint_errors"]


def test_healthy_content_shape_and_order(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        body = client.get("/api/jurix/content").json()
    assert body["configured"] is True and body["lint_errors"] == []
    slugs = [s["slug"] for s in body["scripts"]]
    assert slugs == ["talk", "pitch-1", "pitch-3", "qa"]
    talk = body["scripts"][0]
    assert set(talk) == {"slug", "title", "blocks", "rehearsal"}
    assert [s["rehearsal"] for s in body["scripts"]] == [True, True, True, False]
    assert talk["blocks"][0] == {"n": 1, "title": "Opening", "target_s": 20}
    first = body["items"][0]
    assert first == {
        "id": TERM, "kind": "term", "source": "terms", "block_n": None, "block_title": None,
        "category": "sounds", "note": "th then sh", "display": "threshold",
        "spoken": "threshold", "attempts": 0, "last_score": None, "best_score": None,
        "last_attempt_id": None,
    }
    assert [i["kind"] for i in body["items"][:6]] == ["term"] * 3 + ["number"] * 2 + ["sentence"]


def test_summaries_update_after_attempts_and_are_shared(
    tmp_path: Path, content_dir: Path
) -> None:
    with make_client(tmp_path, content_dir) as client:
        first = attempt(client, SHARED)
        second = attempt(client, SHARED)
        rows = by_id(client.get("/api/jurix/content").json())[SHARED]
    assert len(rows) == 3  # same sentence in three scripts
    for row in rows:
        assert row["attempts"] == 2
        assert row["last_score"] == 84.0 and row["best_score"] == 84.0
        assert row["last_attempt_id"] == second.json()["attempt_id"] != first.json()["attempt_id"]


def test_reload_picks_up_edited_files(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        before = client.get("/api/jurix/content").json()
        with (content_dir / "terms.tsv").open("a", encoding="utf-8") as f:
            f.write("court\tnames\t\n")
        stale = client.get("/api/jurix/content").json()
        fresh = client.get("/api/jurix/content?reload=1").json()
        assert len(stale["items"]) == len(before["items"])
        assert len(fresh["items"]) == len(before["items"]) + 1
        assert len(client.get("/api/jurix/content").json()["items"]) == len(fresh["items"])


# model audio


def test_model_audio_is_synthesised_once_and_cached(tmp_path: Path, content_dir: Path) -> None:
    tts = FakeSynthesizer()
    with make_client(tmp_path, content_dir, synthesizer=tts) as client:
        first = client.get(f"/api/jurix/items/{TERM}/model")
        second = client.get(f"/api/jurix/items/{TERM}/model")
    assert first.status_code == 200 and first.headers["content-type"] == "audio/wav"
    assert first.content == second.content and first.content[:4] == b"RIFF"
    assert tts.calls == [("threshold", "narrator", "en")]
    assert (tmp_path / "data" / "jurix-speech" / f"{TERM}-fake-tts-fake-en-narrator.wav").exists()


def test_model_audio_speaks_the_spoken_form(tmp_path: Path, content_dir: Path) -> None:
    tts = FakeSynthesizer()
    with make_client(tmp_path, content_dir, synthesizer=tts) as client:
        assert client.get("/api/jurix/items/801a3aae7dc0/model").status_code == 200
    assert tts.calls[0][0] == "zero point eight seven one"


def test_model_audio_503_when_synthesizer_unavailable(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir, synthesizer=UnavailableSynthesizer()) as client:
        r = client.get(f"/api/jurix/items/{TERM}/model")
    assert r.status_code == 503
    assert r.json()["detail"] == {"code": "tts_unavailable", "message": "no voices here"}


def test_model_audio_503_when_synthesis_fails(tmp_path: Path, content_dir: Path) -> None:
    tts = FakeSynthesizer()
    tts.fail = True
    with make_client(tmp_path, content_dir, synthesizer=tts) as client:
        r = client.get(f"/api/jurix/items/{TERM}/model")
    assert r.status_code == 503 and r.json()["detail"]["message"] == "synthesis failed"


def test_model_audio_unknown_item(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        assert client.get("/api/jurix/items/nope/model").status_code == 404


# attempts


def test_attempt_happy_path(tmp_path: Path, content_dir: Path) -> None:
    assessor = FakePronunciationAssessor()
    with make_client(tmp_path, content_dir, assessor=assessor) as client:
        r = attempt(client, TERM)
        assert r.status_code == 201
        body = r.json()
        assert set(body) == {"attempt_id", "item_id", "score", "duration_ms", "result",
                             "capture_verification"}
        assert body["item_id"] == TERM and body["score"] == 84.0
        assert 900 <= body["duration_ms"] <= 1100
        assert body["capture_verification"] == {"ok": True, "problems": []}
        assert body["result"]["transcript"] == "threshold"
        assert body["result"]["words"][0]["score"] == 84.0
        assert [t for _, t in assessor.calls] == ["threshold"]

        stored = client.get(f"/api/jurix/attempts/{body['attempt_id']}")
        assert stored.status_code == 200
        assert stored.json() == {k: v for k, v in body.items() if k != "capture_verification"}
        assert client.get("/api/jurix/attempts/999").status_code == 404

    recordings = list((tmp_path / "data" / "jurix-recordings").iterdir())
    assert sorted(p.name.endswith(".raw.wav") for p in recordings) == [False, True]


def test_attempt_assesses_the_spoken_form_with_the_lexicon(
    tmp_path: Path, content_dir: Path
) -> None:
    assessor = FakeLexiconAssessor()
    with make_client(tmp_path, content_dir, assessor=assessor) as client:
        assert attempt(client, "7d4ff4163719").status_code == 201  # BERTimbau
    [(transcript, lexicon)] = assessor.lexicon_calls
    assert transcript == "BERTimbau"
    assert "bertimbau" in lexicon
    assert assessor.calls == [(assessor.calls[0][0], "BERTimbau")]  # delegated once, via the fake


def test_attempt_with_unreported_capture_settings_is_flagged_not_rejected(
    tmp_path: Path, content_dir: Path
) -> None:
    bad = {**GOOD, "autoGainControl": True}
    with make_client(tmp_path, content_dir) as client:
        body = attempt(client, TERM, meta=bad).json()
    assert body["capture_verification"]["ok"] is False
    assert "autoGainControl" in body["capture_verification"]["problems"][0]


@pytest.mark.parametrize("meta", ["not json", "[1, 2]"])
def test_attempt_rejects_unusable_capture_meta(
    tmp_path: Path, content_dir: Path, meta: str
) -> None:
    with make_client(tmp_path, content_dir) as client:
        r = attempt(client, TERM, meta=meta)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_capture_meta"


def test_attempt_too_short_is_refused_and_cleaned_up(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        r = attempt(client, TERM, audio=wav_bytes(0.1))
        assert client.get("/api/jurix/weak-words").json() == {"words": []}
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "too_short",
        "message": "The recording is shorter than 0.25 seconds. Record the whole item.",
    }
    assert list((tmp_path / "data" / "jurix-recordings").iterdir()) == []


def test_attempt_too_long_is_refused_and_cleaned_up(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        r = attempt(client, TERM, audio=wav_bytes(31.0, sample_rate=8000))
        summary = by_id(client.get("/api/jurix/content").json())[TERM][0]
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "too_long"
    assert "30 seconds" in r.json()["detail"]["message"]
    assert list((tmp_path / "data" / "jurix-recordings").iterdir()) == []
    assert summary["attempts"] == 0


def test_attempt_with_undecodable_audio(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        r = attempt(client, TERM, audio=b"this is not audio")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "processing_failed"
    assert list((tmp_path / "data" / "jurix-recordings").iterdir()) == []


def test_attempt_unknown_item(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        assert attempt(client, "nope").status_code == 404


def test_attempt_with_models_missing_mirrors_the_pronunciation_endpoint(
    tmp_path: Path, content_dir: Path
) -> None:
    with make_client(tmp_path, content_dir, assessor=MissingModels()) as client:
        r = attempt(client, TERM)
    assert r.status_code == 503
    assert r.json()["detail"] == {"code": "models_unavailable",
                                  "message": "Pronunciation models are not installed."}
    assert list((tmp_path / "data" / "jurix-recordings").iterdir()) == []


def test_attempt_on_a_shared_id_works_from_any_script(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        r = attempt(client, SHARED)
    assert r.status_code == 201 and r.json()["result"]["transcript"] == "Good morning, everyone."


# audio


def test_attempt_audio_and_clip(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        attempt_id = attempt(client, TERM).json()["attempt_id"]
        full = client.get(f"/api/jurix/attempts/{attempt_id}/audio")
        clip = client.get(f"/api/jurix/attempts/{attempt_id}/audio/clip?start_ms=100&end_ms=300")
        bad = client.get(f"/api/jurix/attempts/{attempt_id}/audio/clip?start_ms=300&end_ms=100")
        missing = client.get("/api/jurix/attempts/999/audio")
    assert full.status_code == 200 and full.headers["content-type"] == "audio/wav"
    assert full.content[:4] == b"RIFF" and len(full.content) > len(clip.content) > 44
    assert clip.status_code == 200 and clip.content[:4] == b"RIFF"
    assert bad.status_code == 422
    assert missing.status_code == 404


# weak words


def test_weak_words_endpoint(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        attempt(client, TERM)
        attempt(client, "7d4ff4163719")
        words = client.get("/api/jurix/weak-words").json()["words"]
    assert {w["word"] for w in words} == {"threshold", "bertimbau"}
    threshold = next(w for w in words if w["word"] == "threshold")
    assert threshold == {"word": "threshold", "mean_score": 84.0, "n": 1,
                         "item_ids": [TERM]}


# isolation


def test_attempts_never_reach_sessions_recordings_or_trends(
    tmp_path: Path, content_dir: Path
) -> None:
    with make_client(tmp_path, content_dir) as client:
        assert attempt(client, TERM).status_code == 201
        assert client.get("/api/sessions").json() == []
        for mode in ("read_aloud", "spontaneous"):
            assert client.get(f"/api/trends/{mode}").json()["series"] == {}
    conn = sqlite3.connect(tmp_path / "data" / "loquor.db")
    assert conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0] == 0
