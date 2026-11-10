"""The rehearsal feature's own SQLite file: sessions, per-slide segments and raw intervals.

Kept apart from the app database so the drill and dialogue tables are never touched."""

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from loquor.db import open_connection, transaction
from loquor.models import Interval

SessionStatus = Literal["recording", "finished", "abandoned"]
FeedbackStatus = Literal["none", "pending", "done", "failed", "unavailable"]
AnalysisStatus = Literal["pending", "running", "done", "failed"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS rehearsal_sessions (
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

CREATE TABLE IF NOT EXISTS rehearsal_segments (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES rehearsal_sessions(id) ON DELETE CASCADE,
    slide_n INTEGER NOT NULL,
    part INTEGER NOT NULL,
    client_started_ms INTEGER,
    client_ended_ms INTEGER,
    raw_wav_path TEXT NOT NULL,
    wav_path TEXT NOT NULL,
    sample_rate INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    capture_meta TEXT NOT NULL,
    analysis_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (analysis_status IN ('pending', 'running', 'done', 'failed')),
    analysis_error TEXT,
    asr_words_json TEXT,
    nuclei_json TEXT,
    UNIQUE (session_id, slide_n, part)
);

CREATE TABLE IF NOT EXISTS rehearsal_intervals (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER NOT NULL REFERENCES rehearsal_segments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('speech', 'silence')),
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rehearsal_intervals_segment ON rehearsal_intervals(segment_id);
"""


@dataclass(frozen=True)
class RehearsalSession:
    id: int
    started_at: str
    finished_at: str | None
    status: SessionStatus
    language: str
    pause_threshold_ms: int
    script_json: str
    script_path: str | None
    feedback_status: FeedbackStatus
    feedback_json: str | None
    feedback_error: str | None
    feedback_model: str | None


@dataclass(frozen=True)
class Segment:
    id: int
    session_id: int
    slide_n: int
    part: int
    client_started_ms: int | None
    client_ended_ms: int | None
    raw_wav_path: str
    wav_path: str
    sample_rate: int
    duration_ms: int
    capture_meta: str
    analysis_status: AnalysisStatus
    analysis_error: str | None
    asr_words_json: str | None
    nuclei_json: str | None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the rehearsal database, creating its schema if needed. Never the drill schema."""
    conn = open_connection(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _session(row: sqlite3.Row) -> RehearsalSession:
    return RehearsalSession(
        id=row["id"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        status=row["status"],
        language=row["language"],
        pause_threshold_ms=row["pause_threshold_ms"],
        script_json=row["script_json"],
        script_path=row["script_path"],
        feedback_status=row["feedback_status"],
        feedback_json=row["feedback_json"],
        feedback_error=row["feedback_error"],
        feedback_model=row["feedback_model"],
    )


def _segment(row: sqlite3.Row) -> Segment:
    return Segment(
        id=row["id"],
        session_id=row["session_id"],
        slide_n=row["slide_n"],
        part=row["part"],
        client_started_ms=row["client_started_ms"],
        client_ended_ms=row["client_ended_ms"],
        raw_wav_path=row["raw_wav_path"],
        wav_path=row["wav_path"],
        sample_rate=row["sample_rate"],
        duration_ms=row["duration_ms"],
        capture_meta=row["capture_meta"],
        analysis_status=row["analysis_status"],
        analysis_error=row["analysis_error"],
        asr_words_json=row["asr_words_json"],
        nuclei_json=row["nuclei_json"],
    )


def create_session(
    conn: sqlite3.Connection,
    *,
    pause_threshold_ms: int,
    script_json: str,
    script_path: str | None,
    language: str = "pt",
) -> int:
    cur = conn.execute(
        "INSERT INTO rehearsal_sessions"
        " (started_at, language, pause_threshold_ms, script_json, script_path)"
        " VALUES (?, ?, ?, ?, ?)",
        (_now(), language, pause_threshold_ms, script_json, script_path),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_session(conn: sqlite3.Connection, session_id: int) -> RehearsalSession | None:
    row = conn.execute("SELECT * FROM rehearsal_sessions WHERE id = ?", (session_id,)).fetchone()
    return _session(row) if row else None


def list_sessions(conn: sqlite3.Connection) -> list[RehearsalSession]:
    rows = conn.execute("SELECT * FROM rehearsal_sessions ORDER BY id DESC").fetchall()
    return [_session(r) for r in rows]


def set_session_status(conn: sqlite3.Connection, session_id: int, status: SessionStatus) -> None:
    conn.execute(
        "UPDATE rehearsal_sessions SET status = ?,"
        " finished_at = CASE WHEN ? != 'recording' AND finished_at IS NULL THEN ?"
        " ELSE finished_at END WHERE id = ?",
        (status, status, _now(), session_id),
    )


def set_feedback(
    conn: sqlite3.Connection,
    session_id: int,
    status: FeedbackStatus,
    *,
    feedback_json: str | None = None,
    error: str | None = None,
    model: str | None = None,
) -> None:
    conn.execute(
        "UPDATE rehearsal_sessions SET feedback_status = ?, feedback_json = ?,"
        " feedback_error = ?, feedback_model = ? WHERE id = ?",
        (status, feedback_json, error, model, session_id),
    )


def segment_exists(conn: sqlite3.Connection, session_id: int, slide_n: int, part: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM rehearsal_segments WHERE session_id = ? AND slide_n = ? AND part = ?",
        (session_id, slide_n, part),
    ).fetchone()
    return row is not None


def create_segment(
    conn: sqlite3.Connection,
    *,
    session_id: int,
    slide_n: int,
    part: int,
    client_started_ms: int | None,
    client_ended_ms: int | None,
    raw_wav_path: str,
    wav_path: str,
    sample_rate: int,
    duration_ms: int,
    capture_meta: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO rehearsal_segments (session_id, slide_n, part, client_started_ms,"
        " client_ended_ms, raw_wav_path, wav_path, sample_rate, duration_ms, capture_meta)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            session_id,
            slide_n,
            part,
            client_started_ms,
            client_ended_ms,
            raw_wav_path,
            wav_path,
            sample_rate,
            duration_ms,
            capture_meta,
        ),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_segment(conn: sqlite3.Connection, segment_id: int) -> Segment | None:
    row = conn.execute("SELECT * FROM rehearsal_segments WHERE id = ?", (segment_id,)).fetchone()
    return _segment(row) if row else None


def list_segments(conn: sqlite3.Connection, session_id: int) -> list[Segment]:
    rows = conn.execute(
        "SELECT * FROM rehearsal_segments WHERE session_id = ? ORDER BY slide_n, part",
        (session_id,),
    ).fetchall()
    return [_segment(r) for r in rows]


def set_segment_analysis(
    conn: sqlite3.Connection,
    segment_id: int,
    status: AnalysisStatus,
    error: str | None = None,
    *,
    asr_words_json: str | None = None,
    nuclei_json: str | None = None,
) -> None:
    conn.execute(
        "UPDATE rehearsal_segments SET analysis_status = ?, analysis_error = ?,"
        " asr_words_json = COALESCE(?, asr_words_json), nuclei_json = COALESCE(?, nuclei_json)"
        " WHERE id = ?",
        (status, error, asr_words_json, nuclei_json, segment_id),
    )


def insert_intervals(conn: sqlite3.Connection, segment_id: int, intervals: list[Interval]) -> None:
    """Plain inserts, no transaction of its own: for callers already inside one."""
    conn.executemany(
        "INSERT INTO rehearsal_intervals (segment_id, kind, start_ms, end_ms)"
        " VALUES (?, ?, ?, ?)",
        [(segment_id, i.kind, i.start_ms, i.end_ms) for i in intervals],
    )


def replace_intervals(conn: sqlite3.Connection, segment_id: int, intervals: list[Interval]) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM rehearsal_intervals WHERE segment_id = ?", (segment_id,))
        insert_intervals(conn, segment_id, intervals)


def get_intervals(conn: sqlite3.Connection, segment_id: int) -> list[Interval]:
    rows = conn.execute(
        "SELECT kind, start_ms, end_ms FROM rehearsal_intervals"
        " WHERE segment_id = ? ORDER BY start_ms, id",
        (segment_id,),
    ).fetchall()
    return [Interval(kind=r["kind"], start_ms=r["start_ms"], end_ms=r["end_ms"]) for r in rows]


def unfinished_segment_ids(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM rehearsal_segments WHERE analysis_status IN ('pending', 'running')"
        " ORDER BY id"
    ).fetchall()
    return [r["id"] for r in rows]


def sessions_with_pending_feedback(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM rehearsal_sessions"
        " WHERE status = 'finished' AND feedback_status = 'pending' ORDER BY id"
    ).fetchall()
    return [r["id"] for r in rows]
