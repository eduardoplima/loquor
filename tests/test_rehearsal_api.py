import inspect
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeTranscriber
from fastapi.testclient import TestClient

from loquor.analysis_queue import InlineAnalysisQueue
from loquor.app import create_app
from loquor.rehearsal.feedback import Feedback, FeedbackOverall, FeedbackRequest

FIXTURES = Path(__file__).parent / "fixtures"
SPEECH = (FIXTURES / "speech_gaps.wav").read_bytes()
GOOD = {
    "echoCancellation": False,
    "noiseSuppression": False,
    "autoGainControl": False,
    "sampleRate": 48000,
}


class FakeFeedback:
    name = "fake-feedback"

    def assess(self, request: FeedbackRequest) -> Feedback:
        return Feedback(FeedbackOverall(["bom"], [], []), [])


def make_client(
    tmp_path: Path,
    script: bool = True,
    deck: bool = False,
    feedback: Any = None,
    script_name: str = "roteiro.md",
) -> TestClient:
    script_path = None
    if script:
        script_path = tmp_path / script_name
        script_path.write_text((FIXTURES / "rehearsal_script.md").read_text("utf-8"), "utf-8")
    deck_path = None
    if deck:
        deck_path = tmp_path / "deck"
        deck_path.mkdir()
        (deck_path / "index.html").write_text("<html>deck</html>", encoding="utf-8")
    app = create_app(
        tmp_path / "data",
        transcriber=FakeTranscriber(),
        analysis_queue=InlineAnalysisQueue(),
        speech_queue=InlineAnalysisQueue(),
        rehearsal_script=script_path,
        rehearsal_deck=deck_path,
        rehearsal_feedback=feedback,
    )
    return TestClient(app)


def post_segment(
    client: TestClient, sid: int, slide_n: int, audio: bytes = SPEECH, part: int = 1
) -> Any:
    return client.post(
        f"/api/rehearsal/sessions/{sid}/segments",
        files={"audio": ("a.wav", audio, "audio/wav")},
        data={
            "capture_meta": json.dumps(GOOD),
            "segment_meta": json.dumps(
                {"slide_n": slide_n, "part": part, "client_started_ms": 0, "client_ended_ms": 500}
            ),
        },
    )


def test_script_endpoint_returns_parsed_blocks(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        body = client.get("/api/rehearsal/script").json()
    assert body["title"] == "Título do roteiro"
    assert [s["n"] for s in body["slides"]] == [1, 2, 3, 4]
    assert {"n", "title", "target_s", "text", "word_count"} <= set(body["slides"][0])
    assert "checkpoints" in body and body["total_target_s"] > 0


def test_script_with_a_numbering_gap_is_a_404_with_the_reason(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        path = tmp_path / "roteiro.md"
        path.write_text(path.read_text("utf-8").replace("## S2 —", "## S7 —"), "utf-8")
        r = client.get("/api/rehearsal/script")
        started = client.post("/api/rehearsal/sessions", json={})
    assert r.status_code == 404
    assert "Roteiro inválido" in r.json()["detail"] and "S7" in r.json()["detail"]
    assert started.status_code == 404


def test_script_endpoint_404_when_unconfigured(tmp_path: Path) -> None:
    with make_client(tmp_path, script=False) as client:
        r = client.get("/api/rehearsal/script")
    assert r.status_code == 404
    assert "LOQUOR_REHEARSAL_SCRIPT" in r.json()["detail"]


def test_full_take_through_the_api(tmp_path: Path) -> None:
    with make_client(tmp_path, feedback=FakeFeedback()) as client:
        created = client.post("/api/rehearsal/sessions", json={})
        assert created.status_code == 201
        sid = created.json()["id"]
        assert created.json()["script"]["slides"][0]["n"] == 1
        receipts = [post_segment(client, sid, n, part=p) for n, p in ((1, 1), (2, 1), (2, 2))]
        assert all(r.status_code == 201 for r in receipts)
        assert [r.json()["part"] for r in receipts] == [1, 1, 2]
        assert receipts[0].json()["capture_verification"]["ok"] is True
        assert client.post(f"/api/rehearsal/sessions/{sid}/finish").json() == {
            "id": sid,
            "status": "finished",
        }
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    assert report["analysis_pending"] == 0
    assert report["feedback_status"] == "done"
    expected = (receipts[1].json()["duration_ms"] + receipts[2].json()["duration_ms"]) / 1000
    assert report["slides"][1]["metrics"]["actual_s"] == pytest.approx(expected)


def test_report_threshold_override(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={"pause_threshold_ms": 300}).json()["id"]
        assert client.get(f"/api/rehearsal/sessions/{sid}/report").json()["threshold_ms"] == 300
        r = client.get(f"/api/rehearsal/sessions/{sid}/report", params={"threshold_ms": 500})
        assert r.json()["threshold_ms"] == 500
        assert client.get("/api/rehearsal/sessions/999/report").status_code == 404


def test_report_is_served_while_feedback_is_pending_or_unavailable(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:  # default NoFeedback
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        post_segment(client, sid, 1)
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        r = client.get(f"/api/rehearsal/sessions/{sid}/report")
        assert r.status_code == 200
        assert r.json()["feedback_status"] == "unavailable"
        assert client.post(f"/api/rehearsal/sessions/{sid}/feedback/retry").json() == {
            "id": sid,
            "feedback_status": "pending",
        }


def test_segment_conflicts_and_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        assert post_segment(client, sid, 99).status_code == 409
        assert post_segment(client, 999, 1).status_code == 404
        bad = client.post(
            f"/api/rehearsal/sessions/{sid}/segments",
            files={"audio": ("a.wav", SPEECH, "audio/wav")},
            data={"capture_meta": json.dumps(GOOD), "segment_meta": "not json"},
        )
        assert bad.status_code == 422
        missing_part = client.post(
            f"/api/rehearsal/sessions/{sid}/segments",
            files={"audio": ("a.wav", SPEECH, "audio/wav")},
            data={"capture_meta": json.dumps(GOOD), "segment_meta": json.dumps({"slide_n": 1})},
        )
        assert missing_part.status_code == 422
        assert post_segment(client, sid, 1, part=0).status_code == 422
        monkeypatch.setattr("loquor.rehearsal.service.MAX_UPLOAD_BYTES", 10)
        assert post_segment(client, sid, 1).status_code == 413
        monkeypatch.undo()
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        assert post_segment(client, sid, 1).status_code == 409
        assert client.post(f"/api/rehearsal/sessions/{sid}/finish").status_code == 409
        assert client.post(f"/api/rehearsal/sessions/{sid}/abandon").status_code == 409


def test_rehearsal_never_touches_the_drill_database(tmp_path: Path) -> None:
    with make_client(tmp_path, feedback=FakeFeedback()) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        post_segment(client, sid, 1)
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
    conn = sqlite3.connect(tmp_path / "data" / "loquor.db")
    try:
        assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM recordings").fetchone()[0] == 0
    finally:
        conn.close()


def test_deck_is_served_when_configured(tmp_path: Path) -> None:
    with make_client(tmp_path, deck=True) as client:
        r = client.get("/rehearsal-deck/index.html")
    assert r.status_code == 200 and "deck" in r.text


def test_deck_is_always_revalidated(tmp_path: Path) -> None:
    """The owner edits the deck between takes; without this the browser kept showing the
    old deck (heuristic freshness from Last-Modified) until a hard reload."""
    with make_client(tmp_path, deck=True) as client:
        r = client.get("/rehearsal-deck/index.html")
        etag = r.headers["etag"]
        again = client.get("/rehearsal-deck/index.html", headers={"If-None-Match": etag})
    assert r.headers["cache-control"] == "no-cache"
    assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"


def test_sessions_list_has_totals(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        post_segment(client, sid, 1)
        abandoned = client.post(f"/api/rehearsal/sessions/{sid}/abandon").json()
        rows = client.get("/api/rehearsal/sessions").json()
    assert abandoned == {"id": sid, "status": "abandoned"}
    assert rows[0]["id"] == sid
    assert rows[0]["slides_recorded"] == 1 and rows[0]["total_target_s"] > 0


def test_segments_route_runs_on_the_threadpool(tmp_path: Path) -> None:
    app = make_client(tmp_path).app
    routes = [
        route
        for included in app.routes  # type: ignore[attr-defined]
        if hasattr(included, "original_router")
        for route in included.original_router.routes
    ]
    endpoints = [
        route.endpoint
        for route in routes
        if getattr(route, "path", None) == "/api/rehearsal/sessions/{session_id}/segments"
    ]
    assert len(endpoints) == 1
    assert not inspect.iscoroutinefunction(endpoints[0])


def test_duplicate_segment_is_409_and_not_stored(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        assert post_segment(client, sid, 2, part=1).status_code == 201
        again = post_segment(client, sid, 2, part=1)
        assert again.status_code == 409
        assert again.json()["detail"] == "segmento já recebido"
        rows = client.get("/api/rehearsal/sessions").json()
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    assert rows[0]["slides_recorded"] == 1
    assert report["slides"][1]["metrics"]["actual_s"] > 0


def _fail_segment(client: TestClient, segment_id: int) -> None:
    conn: sqlite3.Connection = client.app.state.rehearsal_db  # type: ignore[attr-defined]
    conn.execute(
        "UPDATE rehearsal_segments SET analysis_status = 'failed' WHERE id = ?", (segment_id,)
    )


def test_reanalyze_route_requeues_a_failed_segment(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg_id = post_segment(client, sid, 1).json()["segment_id"]
        _fail_segment(client, seg_id)
        failed = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
        r = client.post(f"/api/rehearsal/sessions/{sid}/segments/{seg_id}/reanalyze")
        after = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    [ref] = failed["slides"][0]["segments"]
    assert (ref["id"], ref["part"], ref["analysis_status"]) == (seg_id, 1, "failed")
    assert r.status_code == 200
    assert r.json() == {"segment_id": seg_id, "analysis_status": "pending"}
    assert after["slides"][0]["analysis_status"] == "done"  # the inline queue ran it


def test_reanalyze_route_conflict_when_not_failed(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg_id = post_segment(client, sid, 1).json()["segment_id"]
        r = client.post(f"/api/rehearsal/sessions/{sid}/segments/{seg_id}/reanalyze")
    assert r.status_code == 409


def test_reanalyze_route_404_for_another_sessions_segment(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        other = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg_id = post_segment(client, sid, 1).json()["segment_id"]
        _fail_segment(client, seg_id)
        wrong = client.post(f"/api/rehearsal/sessions/{other}/segments/{seg_id}/reanalyze")
        missing = client.post(f"/api/rehearsal/sessions/{sid}/segments/999/reanalyze")
    assert wrong.status_code == 404 and missing.status_code == 404


def edit(client: TestClient, sid: int, text: str, slide_n: int = 2, part: int = 1) -> Any:
    return client.post(
        f"/api/rehearsal/sessions/{sid}/edits",
        json={"slide_n": slide_n, "part": part, "elapsed_ms": 1000, "text": text},
    )


def test_edit_then_next_session_starts_from_it(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        first = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        resp = edit(client, first, "Texto novo aqui.")
        assert resp.status_code == 201
        assert resp.json()["text"] == "Texto novo aqui."
        assert resp.json()["word_count"] == 3
        assert {"edit_id", "slide_n"} <= set(resp.json())
        assert client.get("/api/rehearsal/script").json()["slides"][1]["text"] == "Texto novo aqui."
        client.post(f"/api/rehearsal/sessions/{first}/finish")
        second = client.post("/api/rehearsal/sessions", json={}).json()
        assert second["script"]["slides"][1]["text"] == "Texto novo aqui."
        report = client.get(f"/api/rehearsal/sessions/{first}/report").json()
    slide = report["slides"][1]
    assert slide["text_before"] != slide["text_after"]
    assert report["slides_edited"] == 1


def test_edit_validation(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        assert edit(client, sid, "   ").status_code == 422
        bad = edit(client, sid, "linha\n## título")
        assert bad.status_code == 422
        assert "o texto não pode ter linha começando com '## '" in bad.json()["detail"]
        assert edit(client, sid, "Começo.").status_code == 409
        assert edit(client, 999, "Outro.").status_code == 404
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        assert edit(client, sid, "Depois de acabar.").status_code == 409


def test_download_is_markdown_that_parses_to_the_current_script(tmp_path: Path) -> None:
    from dataclasses import asdict

    from loquor.rehearsal.script import parse_script

    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        edit(client, sid, "Texto novo aqui.")
        resp = client.get("/api/rehearsal/script/download")
        current = client.get("/api/rehearsal/script").json()
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/markdown")
    assert 'filename="roteiro.md"' in resp.headers["content-disposition"]
    assert asdict(parse_script(resp.text)) == current


def test_download_of_a_non_latin1_file_name(tmp_path: Path) -> None:
    from loquor.rehearsal.script import parse_script

    with make_client(tmp_path, script_name="roteiro — final.md") as client:
        resp = client.get("/api/rehearsal/script/download")
    assert resp.status_code == 200
    header = resp.headers["content-disposition"]
    assert "filename*=UTF-8''roteiro%20%E2%80%94%20final.md" in header
    assert 'filename="roteiro.md"' in header
    parse_script(resp.text)


def test_content_disposition_keeps_a_plain_name_and_replaces_a_quote() -> None:
    from loquor.rehearsal.routes import content_disposition

    assert content_disposition("r.md") == "attachment; filename=\"r.md\"; filename*=UTF-8''r.md"
    assert content_disposition('a"b.md').startswith('attachment; filename="roteiro.md"; ')


def test_download_without_a_script_is_404(tmp_path: Path) -> None:
    with make_client(tmp_path, script=False) as client:
        assert client.get("/api/rehearsal/script/download").status_code == 404


def test_seed_file_changes_are_ignored_after_the_seed(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        before = client.get("/api/rehearsal/script").json()
        (tmp_path / "roteiro.md").write_text("# Outro\n\n## 1. Nada (10s)\n\nX.\n", "utf-8")
        assert client.get("/api/rehearsal/script").json() == before


def test_report_of_a_session_without_script_id(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        conn: sqlite3.Connection = client.app.state.rehearsal_db  # type: ignore[attr-defined]
        conn.execute("UPDATE rehearsal_sessions SET script_id = NULL WHERE id = ?", (sid,))
        conn.commit()
        resp = client.get(f"/api/rehearsal/sessions/{sid}/report")
    assert resp.status_code == 200
    assert resp.json()["slides_edited"] == 0


def put_slide(client: TestClient, slide_n: int, text: str) -> Any:
    return client.put(f"/api/rehearsal/script/slides/{slide_n}", json={"text": text})


def test_put_script_slide_edits_the_living_script(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        resp = put_slide(client, 2, "Texto novo aqui.")
        assert resp.status_code == 200
        assert resp.json()["text"] == "Texto novo aqui."
        assert resp.json()["word_count"] == 3
        assert resp.json()["slide_n"] == 2
        assert "edit_id" in resp.json()
        assert client.get("/api/rehearsal/script").json()["slides"][1]["text"] == "Texto novo aqui."
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    assert report["slides_edited"] == 0
    assert report["slides"][1]["text_before"] == "Texto novo aqui."


def test_put_script_slide_errors(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        assert put_slide(client, 2, "   ").status_code == 422
        bad = put_slide(client, 2, "linha\n## título")
        assert bad.status_code == 422
        assert "o texto não pode ter linha começando com '## '" in bad.json()["detail"]
        same = put_slide(client, 2, "Começo.")
        assert same.status_code == 409
        assert same.json()["detail"] == "texto igual ao atual"
        assert put_slide(client, 99, "Outro.").status_code == 404
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        busy = put_slide(client, 2, "Durante.")
        assert busy.status_code == 409
        assert busy.json()["detail"] == "Há um ensaio em andamento."
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        assert put_slide(client, 2, "Depois.").status_code == 200
    with make_client(tmp_path / "noscript", script=False) as client:
        assert put_slide(client, 2, "Texto.").status_code == 404


def test_segment_audio_serves_the_raw_capture(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg = post_segment(client, sid, 1).json()["segment_id"]
        resp = client.get(f"/api/rehearsal/sessions/{sid}/segments/{seg}/audio")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("audio/wav")
        assert resp.content == SPEECH  # the bytes as uploaded, not the 16 kHz analysis copy
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    [ref] = report["slides"][0]["segments"]
    assert ref["id"] == seg
    assert ref["duration_ms"] > 0


def test_segment_audio_honours_range_requests(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg = post_segment(client, sid, 1).json()["segment_id"]
        resp = client.get(
            f"/api/rehearsal/sessions/{sid}/segments/{seg}/audio", headers={"Range": "bytes=0-99"}
        )
        assert resp.status_code == 206
        assert resp.headers["content-range"].startswith("bytes 0-99/")
        assert len(resp.content) == 100


def test_segment_audio_not_found_cases(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg = post_segment(client, sid, 1).json()["segment_id"]
        other = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        base = "/api/rehearsal/sessions"
        assert client.get(f"{base}/{other}/segments/{seg}/audio").status_code == 404
        assert client.get(f"{base}/{sid}/segments/999/audio").status_code == 404
        assert client.get(f"{base}/999/segments/{seg}/audio").status_code == 404
        raw = next((tmp_path / "data" / "rehearsal-recordings").glob("*.raw.wav"))
        raw.unlink()
        gone = client.get(f"/api/rehearsal/sessions/{sid}/segments/{seg}/audio")
        assert gone.status_code == 404
        assert "não encontrado" in gone.json()["detail"]


# --- single-slide takes --------------------------------------------------------------------


class RecordingFeedback(FakeFeedback):
    def __init__(self) -> None:
        self.requests: list[FeedbackRequest] = []

    def assess(self, request: FeedbackRequest) -> Feedback:
        self.requests.append(request)
        return super().assess(request)


def test_single_slide_take_reports_only_that_slide(tmp_path: Path) -> None:
    feedback = RecordingFeedback()
    with make_client(tmp_path, feedback=feedback) as client:
        full = client.get("/api/rehearsal/script").json()
        created = client.post("/api/rehearsal/sessions", json={"slide_n": 3})
        assert created.status_code == 201
        assert created.json()["slide_n"] == 3
        # the client still gets the whole script: it indexes slides by number
        assert len(created.json()["script"]["slides"]) == 4
        sid = created.json()["id"]
        assert post_segment(client, sid, 3).status_code == 201
        other = post_segment(client, sid, 2)
        assert other.status_code == 409  # a single-slide take holds no other slide
        assert client.post(f"/api/rehearsal/sessions/{sid}/finish").status_code == 200

        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
        target = full["slides"][2]["target_s"]
        assert report["slide_n"] == 3
        assert [s["metrics"]["n"] for s in report["slides"]] == [3]
        assert report["checkpoints"] == []
        assert report["totals"]["target_s"] == target
        assert report["totals"]["words_scripted"] == full["slides"][2]["word_count"]
        # feedback is on demand: nothing was asked at finish
        assert report["feedback_status"] == "none"
        assert feedback.requests == []

        row = next(r for r in client.get("/api/rehearsal/sessions").json() if r["id"] == sid)
        assert row["slide_n"] == 3
        assert row["total_target_s"] == target
        assert row["slides_recorded"] == 1


def test_single_slide_feedback_is_requested_on_demand_for_that_slide(tmp_path: Path) -> None:
    feedback = RecordingFeedback()
    with make_client(tmp_path, feedback=feedback) as client:
        sid = client.post("/api/rehearsal/sessions", json={"slide_n": 2}).json()["id"]
        post_segment(client, sid, 2)
        # not before the take is finished
        assert client.post(f"/api/rehearsal/sessions/{sid}/feedback/retry").status_code == 409
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        assert client.post(f"/api/rehearsal/sessions/{sid}/feedback/retry").status_code == 200
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
        assert report["feedback_status"] == "done"
        assert [[s.n for s in r.slides] for r in feedback.requests] == [[2]]
        # once given, it is not asked again
        assert client.post(f"/api/rehearsal/sessions/{sid}/feedback/retry").status_code == 409


def test_full_take_is_unchanged_by_the_slide_scope(tmp_path: Path) -> None:
    feedback = RecordingFeedback()
    with make_client(tmp_path, feedback=feedback) as client:
        created = client.post("/api/rehearsal/sessions", json={})
        sid = created.json()["id"]
        assert created.json()["slide_n"] is None
        post_segment(client, sid, 1)
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
        assert report["slide_n"] is None
        assert len(report["slides"]) == 4
        assert len(feedback.requests) == 1  # asked at finish, as before
        row = client.get("/api/rehearsal/sessions").json()[0]
        assert row["slide_n"] is None


def test_single_slide_start_rejects_a_slide_outside_the_script(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        assert client.post("/api/rehearsal/sessions", json={"slide_n": 9}).status_code == 409
        assert client.post("/api/rehearsal/sessions", json={"slide_n": 0}).status_code == 422
        assert client.get("/api/rehearsal/sessions").json() == []
