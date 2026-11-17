"""English timed rehearsals of the JURIX scripts, end to end on fakes: their own databases,
never rehearsal.db, never each other's, and a clear refusal when JURIX is not usable."""

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fakes import FakePronunciationAssessor, FakeSynthesizer, FakeTranscriber
from fastapi.testclient import TestClient

from loquor.analysis_queue import InlineAnalysisQueue
from loquor.app import create_app
from loquor.jurix.rehearsal import LINT_ERRORS, NOT_CONFIGURED
from loquor.rehearsal.feedback import Feedback, FeedbackOverall, FeedbackRequest
from loquor.rehearsal.profile import ENGLISH

FIXTURES = Path(__file__).parent / "fixtures"
SPEECH = (FIXTURES / "speech_gaps.wav").read_bytes()
GOOD = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False,
        "sampleRate": 48000}
SLUGS = ("talk", "pitch-1", "pitch-3")


class RecordingTranscriber(FakeTranscriber):
    def __init__(self) -> None:
        super().__init__([("So", 100, 300), ("um", 350, 500), ("good", 550, 800),
                          ("morning", 850, 1100)])
        self.languages: list[str] = []

    def transcribe(self, wav_path: Path, language: str = "en") -> Any:
        self.languages.append(language)
        return super().transcribe(wav_path, language)


class EnglishFeedback:
    name = "fake-english"

    def __init__(self) -> None:
        self.requests: list[FeedbackRequest] = []

    def assess(self, request: FeedbackRequest) -> Feedback:
        self.requests.append(request)
        return Feedback(FeedbackOverall(["Clear."], [], []), [])


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    target = tmp_path / "jurix"
    shutil.copytree(FIXTURES / "jurix", target)
    return target


def make_client(
    tmp_path: Path,
    jurix_dir: Path | None,
    transcriber: Any = None,
    feedback: Any = None,
    pt_script: bool = False,
) -> TestClient:
    script = None
    if pt_script:
        script = tmp_path / "roteiro.md"
        script.write_text((FIXTURES / "rehearsal_script.md").read_text("utf-8"), "utf-8")
    app = create_app(
        tmp_path / "data",
        transcriber=transcriber or FakeTranscriber(),
        pronunciation_assessor=FakePronunciationAssessor(),
        synthesizer=FakeSynthesizer(),
        analysis_queue=InlineAnalysisQueue(),
        speech_queue=InlineAnalysisQueue(),
        rehearsal_script=script,
        jurix_dir=jurix_dir,
        jurix_rehearsal_feedback=feedback,
    )
    return TestClient(app)


def post_segment(client: TestClient, base: str, sid: int, slide_n: int, part: int = 1) -> Any:
    return client.post(
        f"{base}/sessions/{sid}/segments",
        files={"audio": ("a.wav", SPEECH, "audio/wav")},
        data={"capture_meta": json.dumps(GOOD),
              "segment_meta": json.dumps({"slide_n": slide_n, "part": part})},
    )


def count_sessions(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return int(conn.execute("SELECT count(*) FROM rehearsal_sessions").fetchone()[0])
    finally:
        conn.close()


# a full English run


def test_talk_run_through_end_to_end(tmp_path: Path, content_dir: Path) -> None:
    tr = RecordingTranscriber()
    feedback = EnglishFeedback()
    base = "/api/jurix/rehearsal/talk"
    with make_client(tmp_path, content_dir, tr, feedback) as client:
        script = client.get(f"{base}/script").json()
        assert script["title"] == "Fixture talk"
        assert [s["title"] for s in script["slides"]] == ["Opening", "Results"]
        created = client.post(f"{base}/sessions", json={})
        assert created.status_code == 201
        sid = created.json()["id"]
        receipts = [post_segment(client, base, sid, n) for n in (1, 2)]
        assert all(r.status_code == 201 for r in receipts)
        again = post_segment(client, base, sid, 1)
        assert again.status_code == 409 and again.json()["detail"] == "segment already received"
        assert client.post(f"{base}/sessions/{sid}/finish").json() == {
            "id": sid, "status": "finished"}
        report = client.get(f"{base}/sessions/{sid}/report").json()
        listed = client.get(f"{base}/sessions").json()
        not_recording = client.post(f"{base}/sessions/{sid}/finish")
        download = client.get(f"{base}/script/download")
    assert tr.languages == ["en", "en"]
    assert report["analysis_pending"] == 0
    assert report["totals"]["crutch_words"] == {"so": 2, "um": 2}
    assert report["totals"]["crutch_caveat"] == ENGLISH.crutch_caveat
    assert report["feedback_status"] == "done"
    assert report["feedback"]["overall"]["strengths"] == ["Clear."]
    assert report["feedback_model"] == "fake-english"
    assert [s.title for s in feedback.requests[0].slides] == ["Opening", "Results"]
    assert [row["id"] for row in listed] == [sid]
    assert not_recording.status_code == 409
    assert not_recording.json()["detail"] == "The session is not recording."
    assert download.status_code == 200 and 'filename="talk.md"' in download.headers[
        "content-disposition"]


def test_session_is_stored_as_english(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        client.post("/api/jurix/rehearsal/pitch-1/sessions", json={})
    conn = sqlite3.connect(tmp_path / "data" / "jurix-rehearsal-pitch-1.db")
    try:
        assert conn.execute("SELECT language FROM rehearsal_sessions").fetchall() == [("en",)]
    finally:
        conn.close()


def test_default_feedback_is_off_and_english(tmp_path: Path, content_dir: Path) -> None:
    base = "/api/jurix/rehearsal/pitch-3"
    with make_client(tmp_path, content_dir) as client:
        sid = client.post(f"{base}/sessions", json={}).json()["id"]
        post_segment(client, base, sid, 1)
        client.post(f"{base}/sessions/{sid}/finish")
        report = client.get(f"{base}/sessions/{sid}/report").json()
    assert report["feedback_status"] == "unavailable"
    assert report["feedback_error"] == "No feedback configured."


def test_every_slug_serves_its_own_script(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir) as client:
        titles = {s: client.get(f"/api/jurix/rehearsal/{s}/script").json()["title"]
                  for s in SLUGS}
        qa = client.get("/api/jurix/rehearsal/qa/script")
    assert titles == {"talk": "Fixture talk", "pitch-1": "Fixture pitch, one minute",
                      "pitch-3": "Fixture pitch, three minutes"}
    assert qa.status_code == 404  # qa is drilled, never rehearsed


# isolation


def test_runs_stay_in_their_own_database(tmp_path: Path, content_dir: Path) -> None:
    feedback = EnglishFeedback()
    base = "/api/jurix/rehearsal/talk"
    with make_client(tmp_path, content_dir, feedback=feedback, pt_script=True) as client:
        sid = client.post(f"{base}/sessions", json={}).json()["id"]
        post_segment(client, base, sid, 1)
        client.post(f"{base}/sessions/{sid}/finish")
        assert client.get("/api/rehearsal/sessions").json() == []
        assert client.get("/api/jurix/rehearsal/pitch-1/sessions").json() == []
        assert client.get("/api/jurix/rehearsal/pitch-3/sessions").json() == []
        assert client.get(f"/api/jurix/rehearsal/pitch-1/sessions/{sid}/report").status_code \
            == 404
        pt_sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        assert client.get("/api/rehearsal/sessions").json()[0]["id"] == pt_sid
        assert [r["id"] for r in client.get(f"{base}/sessions").json()] == [sid]
    data = tmp_path / "data"
    assert count_sessions(data / "jurix-rehearsal-talk.db") == 1
    assert count_sessions(data / "jurix-rehearsal-pitch-1.db") == 0
    assert count_sessions(data / "jurix-rehearsal-pitch-3.db") == 0
    assert count_sessions(data / "rehearsal.db") == 1  # the Portuguese take only
    conn = sqlite3.connect(data / "rehearsal.db")
    try:
        assert conn.execute("SELECT language FROM rehearsal_sessions").fetchall() == [("pt",)]
        assert conn.execute("SELECT count(*) FROM rehearsal_scripts").fetchone()[0] == 1
    finally:
        conn.close()
    conn = sqlite3.connect(data / "loquor.db")
    try:
        assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
    finally:
        conn.close()
    assert list((data / "jurix-rehearsal-talk-recordings").iterdir())
    assert not list((data / "jurix-rehearsal-pitch-1-recordings").iterdir())
    assert not list((data / "rehearsal-recordings").iterdir())


def test_a_jurix_run_never_writes_rehearsal_db(tmp_path: Path, content_dir: Path) -> None:
    base = "/api/jurix/rehearsal/talk"
    with make_client(tmp_path, content_dir) as client:
        sid = client.post(f"{base}/sessions", json={}).json()["id"]
        post_segment(client, base, sid, 1)
        client.put(f"{base}/script/slides/1", json={"text": "Edited."})  # refused: recording
        client.post(f"{base}/sessions/{sid}/finish")
        assert client.put(f"{base}/script/slides/1", json={"text": "Edited."}).status_code == 200
    conn = sqlite3.connect(tmp_path / "data" / "rehearsal.db")
    try:
        for table in ("rehearsal_sessions", "rehearsal_segments", "rehearsal_scripts",
                      "rehearsal_slide_edits"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    finally:
        conn.close()


# unavailable states


def test_unconfigured_is_404_and_creates_nothing(tmp_path: Path) -> None:
    with make_client(tmp_path, None) as client:
        for slug in SLUGS:
            base = f"/api/jurix/rehearsal/{slug}"
            for r in (client.get(f"{base}/script"), client.get(f"{base}/sessions"),
                      client.post(f"{base}/sessions", json={}),
                      client.get(f"{base}/sessions/1/report")):
                assert r.status_code == 404
                assert r.json()["detail"] == NOT_CONFIGURED
        assert client.get("/api/jurix/content").json()["scripts"] == []
    names = {p.name for p in (tmp_path / "data").iterdir()}
    assert not any(name.startswith("jurix-rehearsal") for name in names)


def test_lint_errors_are_409_until_fixed_and_reloaded(tmp_path: Path, content_dir: Path) -> None:
    terms = content_dir / "terms.tsv"
    good = terms.read_text("utf-8")
    terms.write_text(good + "zzqxj\tnames\t\n", "utf-8")
    with make_client(tmp_path, content_dir) as client:
        r = client.get("/api/jurix/rehearsal/talk/script")
        assert r.status_code == 409 and r.json()["detail"] == LINT_ERRORS
        assert client.post("/api/jurix/rehearsal/talk/sessions", json={}).status_code == 409
        # past takes stay reachable while the lint is red
        assert client.get("/api/jurix/rehearsal/talk/sessions").status_code == 200
        terms.write_text(good, "utf-8")
        assert client.get("/api/jurix/rehearsal/talk/script").status_code == 409  # not reloaded
        assert client.get("/api/jurix/content?reload=1").json()["lint_errors"] == []
        assert client.get("/api/jurix/rehearsal/talk/script").status_code == 200


def test_missing_script_file_is_a_lint_error(tmp_path: Path, content_dir: Path) -> None:
    (content_dir / "pitch_1min.md").unlink()
    with make_client(tmp_path, content_dir) as client:
        body = client.get("/api/jurix/content").json()
        r = client.get("/api/jurix/rehearsal/pitch-1/script")
    assert any(e["kind"] == "missing_file" and e["file"] == "pitch_1min.md"
               for e in body["lint_errors"])
    assert r.status_code == 409 and r.json()["detail"] == LINT_ERRORS


def test_the_portuguese_rehearsal_keeps_its_paths(tmp_path: Path, content_dir: Path) -> None:
    with make_client(tmp_path, content_dir, pt_script=True) as client:
        pt = client.get("/api/rehearsal/script")
        missing = client.post("/api/rehearsal/sessions/999/finish")
    assert pt.status_code == 200 and pt.json()["title"] == "Título do roteiro"
    assert missing.status_code == 404
