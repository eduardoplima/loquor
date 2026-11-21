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


def test_slide_part_is_unique(conn: sqlite3.Connection) -> None:
    sid = _session(conn)
    _segment(conn, sid, slide_n=3, part=1)
    _segment(conn, sid, slide_n=3, part=2)
    _segment(conn, sid, slide_n=4, part=1)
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


OLD_SESSIONS_DDL = """
CREATE TABLE rehearsal_sessions (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'recording'
        CHECK (status IN ('recording', 'finished', 'abandoned')),
    language TEXT NOT NULL DEFAULT 'pt',
    pause_threshold_ms INTEGER NOT NULL,
    script_json TEXT NOT NULL,
    script_path TEXT,
    feedback_status TEXT NOT NULL DEFAULT 'none'
        CHECK (feedback_status IN ('none', 'pending', 'done', 'failed', 'unavailable')),
    feedback_json TEXT,
    feedback_error TEXT,
    feedback_model TEXT
);
"""


def test_working_script_round_trip(conn: sqlite3.Connection) -> None:
    assert rdb.get_working_script(conn, "/a.md") is None
    sid = rdb.create_working_script(conn, "/a.md", "# t\n")
    ws = rdb.get_working_script(conn, "/a.md")
    assert ws is not None and ws.id == sid and ws.markdown == "# t\n"


def _two_sessions(conn: sqlite3.Connection, script_id: int) -> tuple[int, int]:
    return tuple(  # type: ignore[return-value]
        rdb.create_session(
            conn, pause_threshold_ms=250, script_json="{}", script_path=None, script_id=script_id
        )
        for _ in range(2)
    )


def _edit(
    conn: sqlite3.Connection, script_id: int, session_id: int, slide_n: int, part: int, after: str
) -> int:
    return rdb.insert_edit(
        conn,
        script_id=script_id,
        session_id=session_id,
        slide_n=slide_n,
        part=part,
        elapsed_ms=part * 1000,
        before_text="before",
        after_text=after,
    )


def test_edits_latest_per_slide_across_sessions(conn: sqlite3.Connection) -> None:
    script_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    s1, s2 = _two_sessions(conn, script_id)
    _edit(conn, script_id, s1, 2, 1, "b")
    _edit(conn, script_id, s1, 2, 2, "c")
    _edit(conn, script_id, s2, 1, 1, "y")
    assert rdb.latest_texts(conn, script_id) == {1: "y", 2: "c"}
    assert [e.after_text for e in rdb.list_edits(conn, s1)] == ["b", "c"]
    got = rdb.get_session(conn, s1)
    assert got is not None and got.script_id == script_id


def test_deleting_the_working_script_cascades_its_edits(conn: sqlite3.Connection) -> None:
    script_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    s1, _ = _two_sessions(conn, script_id)
    _edit(conn, script_id, s1, 1, 1, "b")
    conn.execute("DELETE FROM rehearsal_scripts")
    assert conn.execute("SELECT COUNT(*) FROM rehearsal_slide_edits").fetchone()[0] == 0
    got = rdb.get_session(conn, s1)
    assert got is not None and got.script_id is None


def test_old_database_without_script_id_is_migrated(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SESSIONS_DDL)
    raw.execute(
        "INSERT INTO rehearsal_sessions (started_at, pause_threshold_ms, script_json)"
        " VALUES ('2026-11-09T10:00:00', 250, '{}')"
    )
    raw.commit()
    raw.close()
    conn = rdb.connect(path)
    got = rdb.get_session(conn, 1)
    assert got is not None and got.script_id is None
    assert "script_id" in {r[1] for r in conn.execute("PRAGMA table_info(rehearsal_sessions)")}
    rdb.connect(path)


def test_reseed_after_a_delete_with_foreign_keys_off_gets_a_new_id(tmp_path: Path) -> None:
    path = tmp_path / "rehearsal.db"
    conn = rdb.connect(path)
    old_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    s1, _ = _two_sessions(conn, old_id)
    _edit(conn, old_id, s1, 2, 1, "orphan")
    raw = sqlite3.connect(path)  # what the sqlite3 CLI does: foreign keys off
    raw.execute("PRAGMA foreign_keys=OFF")
    raw.execute("DELETE FROM rehearsal_scripts")
    raw.commit()
    raw.close()
    new_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    assert new_id != old_id
    assert rdb.latest_texts(conn, new_id) == {}


OLD_SCRIPTS_DDL = """
CREATE TABLE rehearsal_scripts (
    id INTEGER PRIMARY KEY,
    source_path TEXT NOT NULL UNIQUE,
    markdown TEXT NOT NULL,
    seeded_at TEXT NOT NULL
);
"""


def _scripts_sql(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'rehearsal_scripts'"
    ).fetchone()
    return str(row[0])


def test_empty_scripts_table_without_autoincrement_is_recreated(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SCRIPTS_DDL)
    raw.close()
    conn = rdb.connect(path)
    assert "AUTOINCREMENT" in _scripts_sql(conn)
    rdb.connect(path)


def test_scripts_table_with_rows_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SCRIPTS_DDL)
    raw.execute(
        "INSERT INTO rehearsal_scripts (source_path, markdown, seeded_at)"
        " VALUES ('/a.md', '# t', 'x')"
    )
    raw.commit()
    raw.close()
    conn = rdb.connect(path)
    assert "AUTOINCREMENT" not in _scripts_sql(conn)
    ws = rdb.get_working_script(conn, "/a.md")
    assert ws is not None and ws.markdown == "# t"


def test_edit_without_a_session(conn: sqlite3.Connection) -> None:
    script_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    s1, _ = _two_sessions(conn, script_id)
    _edit(conn, script_id, s1, 2, 1, "b")
    rid = rdb.insert_edit(
        conn, script_id=script_id, session_id=None, slide_n=2, part=0, elapsed_ms=0,
        before_text="b", after_text="c",
    )
    assert rid > 0
    assert rdb.latest_texts(conn, script_id) == {2: "c"}
    assert [e.after_text for e in rdb.list_edits(conn, s1)] == ["b"]  # review edits are nobody's


OLD_EDITS_DDL = """
CREATE TABLE rehearsal_scripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_path TEXT NOT NULL UNIQUE,
    markdown TEXT NOT NULL,
    seeded_at TEXT NOT NULL
);
CREATE TABLE rehearsal_slide_edits (
    id INTEGER PRIMARY KEY,
    script_id INTEGER NOT NULL REFERENCES rehearsal_scripts(id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES rehearsal_sessions(id) ON DELETE CASCADE,
    slide_n INTEGER NOT NULL,
    part INTEGER NOT NULL,
    elapsed_ms INTEGER NOT NULL,
    before_text TEXT NOT NULL,
    after_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_rehearsal_slide_edits_script ON rehearsal_slide_edits(script_id, slide_n, id);
"""


def test_old_edits_table_is_rebuilt_with_nullable_session(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SESSIONS_DDL + OLD_EDITS_DDL)
    raw.execute(
        "INSERT INTO rehearsal_scripts (source_path, markdown, seeded_at)"
        " VALUES ('/a.md', '# t', 'x')"
    )
    raw.execute(
        "INSERT INTO rehearsal_sessions (started_at, pause_threshold_ms, script_json)"
        " VALUES ('2026-11-09T10:00:00', 250, '{}')"
    )
    raw.execute(
        "INSERT INTO rehearsal_slide_edits (script_id, session_id, slide_n, part, elapsed_ms,"
        " before_text, after_text, created_at) VALUES (1, 1, 2, 1, 5, 'a', 'b', 'x')"
    )
    raw.commit()
    raw.close()
    conn = rdb.connect(path)
    cols = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(rehearsal_slide_edits)")}
    assert cols["session_id"] == 0  # notnull flag cleared
    [edit] = rdb.list_edits(conn, 1)
    assert (edit.id, edit.session_id, edit.after_text) == (1, 1, "b")
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    names = {r[1] for r in conn.execute("PRAGMA index_list(rehearsal_slide_edits)")}
    assert "idx_rehearsal_slide_edits_script" in names
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.execute("DELETE FROM rehearsal_scripts")  # the cascade survived the rebuild
    assert conn.execute("SELECT COUNT(*) FROM rehearsal_slide_edits").fetchone()[0] == 0
    rdb.connect(path)  # idempotent


def test_old_edits_table_rebuild_keeps_an_orphaned_edit(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)  # foreign keys off, as the sqlite3 CLI
    raw.executescript(OLD_SESSIONS_DDL + OLD_EDITS_DDL)
    raw.execute(
        "INSERT INTO rehearsal_scripts (source_path, markdown, seeded_at)"
        " VALUES ('/a.md', '# t', 'x')"
    )
    raw.execute(
        "INSERT INTO rehearsal_slide_edits (script_id, session_id, slide_n, part, elapsed_ms,"
        " before_text, after_text, created_at) VALUES (1, 99, 2, 1, 5, 'a', 'b', 'x')"
    )
    raw.commit()
    raw.close()
    conn = rdb.connect(path)
    cols = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(rehearsal_slide_edits)")}
    assert cols["session_id"] == 0
    rows = conn.execute(
        "SELECT id, script_id, session_id, after_text FROM rehearsal_slide_edits"
    ).fetchall()
    assert [tuple(r) for r in rows] == [(1, 1, 99, "b")]
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_sessions_gain_the_slide_scope_column_on_an_old_database(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = rdb.connect(path)
    conn.execute("ALTER TABLE rehearsal_sessions DROP COLUMN slide_n")
    conn.execute(
        "INSERT INTO rehearsal_sessions (started_at, pause_threshold_ms, script_json)"
        " VALUES ('2026-01-01T00:00:00', 250, '{}')"
    )
    conn.commit()
    conn.close()
    conn = rdb.connect(path)
    try:
        assert rdb.list_sessions(conn)[0].slide_n is None
        sid = rdb.create_session(
            conn, pause_threshold_ms=250, script_json="{}", script_path=None, slide_n=2
        )
        session = rdb.get_session(conn, sid)
        assert session is not None and session.slide_n == 2
    finally:
        conn.close()
