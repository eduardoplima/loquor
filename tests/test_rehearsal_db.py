import sqlite3
from pathlib import Path

import pytest

from loquor.models import Interval
from loquor.rehearsal import db as rdb


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return rdb.connect(tmp_path / "rehearsal.db")


def _session(conn: sqlite3.Connection) -> int:
    return rdb.create_session(conn, pause_threshold_ms=250, script_json="{}", script_path=None)


def _segment(conn: sqlite3.Connection, session_id: int, slide_n: int = 1, part: int = 1) -> int:
    return rdb.create_segment(
        conn,
        session_id=session_id,
        slide_n=slide_n,
        part=part,
        client_started_ms=0,
        client_ended_ms=1000,
        raw_wav_path="raw.wav",
        wav_path="a.wav",
        sample_rate=16000,
        duration_ms=1000,
        capture_meta="{}",
    )


def test_session_round_trip_defaults(conn: sqlite3.Connection) -> None:
    sid = rdb.create_session(
        conn, pause_threshold_ms=300, script_json='{"a": 1}', script_path="/x/roteiro.md"
    )
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert s.id == sid
    assert s.status == "recording"
    assert s.feedback_status == "none"
    assert s.language == "pt"
    assert s.pause_threshold_ms == 300
    assert s.script_json == '{"a": 1}'
    assert s.script_path == "/x/roteiro.md"
    assert s.finished_at is None
    assert s.feedback_json is None
    assert rdb.get_session(conn, sid + 99) is None


def test_list_sessions_newest_first(conn: sqlite3.Connection) -> None:
    a, b = _session(conn), _session(conn)
    assert [s.id for s in rdb.list_sessions(conn)] == [b, a]


def test_set_session_status_sets_finished_at(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    rdb.set_session_status(conn, sid, "finished")
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert s.status == "finished"
    assert s.finished_at is not None


def test_set_feedback(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    rdb.set_feedback(conn, sid, "done", feedback_json="{}", model="sonnet")
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert (s.feedback_status, s.feedback_json, s.feedback_model) == ("done", "{}", "sonnet")
    rdb.set_feedback(conn, sid, "failed", error="boom")
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert (s.feedback_status, s.feedback_error) == ("failed", "boom")


def test_next_part_and_unique(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    assert rdb.next_part(conn, sid, 3) == 1
    _segment(conn, sid, slide_n=3, part=1)
    assert rdb.next_part(conn, sid, 3) == 2
    assert rdb.next_part(conn, sid, 4) == 1
    with pytest.raises(sqlite3.IntegrityError):
        _segment(conn, sid, slide_n=3, part=1)


def test_segment_round_trip_and_order(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    _segment(conn, sid, slide_n=2, part=1)
    first = _segment(conn, sid, slide_n=1, part=2)
    _segment(conn, sid, slide_n=1, part=1)
    segs = rdb.list_segments(conn, sid)
    assert [(s.slide_n, s.part) for s in segs] == [(1, 1), (1, 2), (2, 1)]
    seg = rdb.get_segment(conn, first)
    assert seg is not None
    assert seg.analysis_status == "pending"
    assert seg.sample_rate == 16000
    assert seg.asr_words_json is None
    assert rdb.get_segment(conn, 9999) is None


def test_set_segment_analysis(conn: sqlite3.Connection) -> None:
    seg_id = _segment(conn, _session(conn))
    rdb.set_segment_analysis(conn, seg_id, "failed", "oops")
    seg = rdb.get_segment(conn, seg_id)
    assert seg is not None
    assert (seg.analysis_status, seg.analysis_error) == ("failed", "oops")
    rdb.set_segment_analysis(conn, seg_id, "done", asr_words_json="[1]", nuclei_json="[2]")
    seg = rdb.get_segment(conn, seg_id)
    assert seg is not None
    assert seg.analysis_error is None
    assert (seg.asr_words_json, seg.nuclei_json) == ("[1]", "[2]")
    rdb.set_segment_analysis(conn, seg_id, "done")
    seg = rdb.get_segment(conn, seg_id)
    assert seg is not None
    assert (seg.asr_words_json, seg.nuclei_json) == ("[1]", "[2]")


def test_intervals_round_trip(conn: sqlite3.Connection) -> None:
    seg_id = _segment(conn, _session(conn))
    ivs = [
        Interval(kind="silence", start_ms=0, end_ms=100),
        Interval(kind="speech", start_ms=100, end_ms=900),
        Interval(kind="silence", start_ms=900, end_ms=1000),
    ]
    rdb.replace_intervals(conn, seg_id, ivs)
    assert rdb.get_intervals(conn, seg_id) == ivs
    rdb.replace_intervals(conn, seg_id, ivs[:1])
    assert rdb.get_intervals(conn, seg_id) == ivs[:1]


def test_unfinished_segment_ids(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    ids = [_segment(conn, sid, part=p) for p in (1, 2, 3, 4)]
    rdb.set_segment_analysis(conn, ids[1], "running")
    rdb.set_segment_analysis(conn, ids[2], "done")
    rdb.set_segment_analysis(conn, ids[3], "failed", "x")
    assert rdb.unfinished_segment_ids(conn) == ids[:2]


def test_cascade_delete(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    seg_id = _segment(conn, sid)
    rdb.replace_intervals(conn, seg_id, [Interval(kind="speech", start_ms=0, end_ms=5)])
    conn.execute("DELETE FROM rehearsal_sessions WHERE id = ?", (sid,))
    assert rdb.get_segment(conn, seg_id) is None
    assert rdb.get_intervals(conn, seg_id) == []


def test_connect_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "rehearsal.db"
    c1 = rdb.connect(path)
    sid = _session(c1)
    c1.close()
    c2 = rdb.connect(path)
    assert rdb.get_session(c2, sid) is not None


def test_sessions_with_pending_feedback(conn: sqlite3.Connection) -> None:
    a, b, c = _session(conn), _session(conn), _session(conn)
    for s in (a, b):
        rdb.set_session_status(conn, s, "finished")
        rdb.set_feedback(conn, s, "pending")
    rdb.set_feedback(conn, b, "done", feedback_json="{}")
    rdb.set_feedback(conn, c, "pending")
    assert rdb.sessions_with_pending_feedback(conn) == [a]
