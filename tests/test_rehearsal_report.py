import json

from loquor.models import Interval
from loquor.rehearsal.db import AnalysisStatus, RehearsalSession, Segment, SlideEdit
from loquor.rehearsal.report import EditRef, build_report, report_json, session_summary
from loquor.rehearsal.script import Checkpoint, Script, ScriptSlide

SCRIPT = Script(
    "t",
    [ScriptSlide(1, "Intro", 10, "a b", 2), ScriptSlide(2, "Fim", 10, "c d", 2)],
    [Checkpoint(2, 10)],
    20,
)


def session() -> RehearsalSession:
    script_json = json.dumps(
        {
            "title": SCRIPT.title,
            "slides": [s.__dict__ for s in SCRIPT.slides],
            "checkpoints": [c.__dict__ for c in SCRIPT.checkpoints],
            "total_target_s": 20,
        }
    )
    return RehearsalSession(
        1,
        "2026-11-09T10:00:00",
        None,
        "recording",
        "pt",
        250,
        script_json,
        None,
        "none",
        None,
        None,
        None,
        None,
    )


def seg(id: int, slide_n: int, part: int, status: AnalysisStatus, words: str | None) -> Segment:
    return Segment(
        id,
        1,
        slide_n,
        part,
        None,
        None,
        "r",
        "w",
        16000,
        5000,
        "{}",
        status,
        None,
        words,
        "[1, 2, 3]" if words else None,
    )


IVS = {
    1: [Interval("speech", 0, 3000), Interval("silence", 3000, 5000)],
    2: [Interval("speech", 0, 5000)],
    3: [Interval("speech", 0, 5000)],
}


def segments() -> list[Segment]:
    return [
        seg(1, 1, 0, "done", '[["olá", 0, 100], ["mundo", 200, 300]]'),
        seg(2, 1, 1, "done", '[["tudo", 0, 100], ["bem", 200, 300]]'),
        seg(3, 2, 0, "pending", None),
    ]


def test_build_report_pending_and_offsets() -> None:
    r = build_report(session(), segments(), lambda sid: IVS[sid], 250)
    assert r.analysis_pending == 1
    s1, s2 = r.slides
    assert s1.transcript == "olá mundo tudo bem"
    assert s1.timeline[2] == Interval("speech", 5000, 10_000)
    assert s2.transcript is None
    assert s2.analysis_status == "pending"
    assert r.totals.actual_s == 15.0
    assert r.checkpoints[0].actual_s == 10.0


def test_report_json_is_serialisable() -> None:
    r = build_report(session(), segments(), lambda sid: IVS[sid], 250)
    d = json.loads(json.dumps(report_json(r)))
    assert d["slides"][0]["timeline"][0] == {"kind": "speech", "start_ms": 0, "end_ms": 3000}


def test_session_summary() -> None:
    s = session_summary(session(), segments())
    assert s["total_actual_s"] == 15.0
    assert s["total_target_s"] == 20
    assert s["slides_recorded"] == 2
    assert s["status"] == "recording"


def test_slide_without_segments_has_status_none() -> None:
    r = build_report(session(), segments()[:2], lambda sid: IVS[sid], 250)
    s2 = r.slides[1]
    assert s2.analysis_status == "none"
    assert s2.metrics.recorded is False and s2.metrics.skipped is False
    assert s2.segments == []


def test_slides_expose_their_segments_with_status() -> None:
    r = build_report(session(), segments(), lambda sid: IVS[sid], 250)
    d = json.loads(json.dumps(report_json(r)))
    assert d["slides"][0]["segments"] == [
        {"id": 1, "part": 0, "analysis_status": "done", "duration_ms": 5000},
        {"id": 2, "part": 1, "analysis_status": "done", "duration_ms": 5000},
    ]
    assert d["slides"][1]["segments"] == [
        {"id": 3, "part": 0, "analysis_status": "pending", "duration_ms": 5000}
    ]


def test_report_texts_before_and_after_with_edits() -> None:
    edits = [SlideEdit(1, 1, 1, 2, 1, 61_000, "c d", "c d e", "2026-11-09T10:01:01")]
    r = build_report(session(), segments(), lambda sid: IVS[sid], 250, edits)
    s2 = r.slides[1]
    assert (s2.text_before, s2.text_after, s2.edited) == ("c d", "c d e", True)
    assert s2.metrics.words_scripted == 3
    assert s2.edits == [EditRef(1, 1, 61_000, "2026-11-09T10:01:01")]
    assert r.slides[0].edited is False
    assert r.slides[0].text_before == r.slides[0].text_after
    assert r.slides_edited == 1


def test_report_without_edits_has_before_equal_after() -> None:
    r = build_report(session(), segments(), lambda sid: IVS[sid], 250)
    for s in r.slides:
        assert s.text_before == s.text_after and not s.edited and s.edits == []
    assert r.slides_edited == 0
