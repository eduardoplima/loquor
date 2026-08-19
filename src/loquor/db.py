import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from loquor.models import Interval, Mode, Recording, Session

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('read_aloud', 'spontaneous')),
    pause_threshold_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    config_snapshot TEXT
);

CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    wav_path TEXT NOT NULL,
    sample_rate INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    capture_meta TEXT
);

CREATE TABLE IF NOT EXISTS intervals (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    kind TEXT NOT NULL CHECK (kind IN ('speech', 'silence')),
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_intervals_recording ON intervals(recording_id);

CREATE TABLE IF NOT EXISTS syllable_nuclei (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    time_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nuclei_recording ON syllable_nuclei(recording_id);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    # Single-user local app: endpoints run in a threadpool, SQLite serializes writes.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(UTC).isoformat()


def create_session(
    conn: sqlite3.Connection,
    mode: Mode,
    pause_threshold_ms: int,
    config_snapshot: str | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, config_snapshot)"
        " VALUES (?, ?, ?, ?)",
        (mode, pause_threshold_ms, _now(), config_snapshot),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_session(conn: sqlite3.Connection, session_id: int) -> Session | None:
    row = conn.execute(
        "SELECT id, mode, pause_threshold_ms, created_at, config_snapshot"
        " FROM sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    return Session(*row) if row else None


def list_sessions(conn: sqlite3.Connection) -> list[Session]:
    rows = conn.execute(
        "SELECT id, mode, pause_threshold_ms, created_at, config_snapshot"
        " FROM sessions ORDER BY id"
    ).fetchall()
    return [Session(*row) for row in rows]


def create_recording(
    conn: sqlite3.Connection,
    session_id: int,
    wav_path: str,
    sample_rate: int,
    duration_ms: int,
    capture_meta: str | None,
) -> int:
    cur = conn.execute(
        "INSERT INTO recordings (session_id, wav_path, sample_rate, duration_ms, capture_meta)"
        " VALUES (?, ?, ?, ?, ?)",
        (session_id, wav_path, sample_rate, duration_ms, capture_meta),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def replace_intervals(
    conn: sqlite3.Connection, recording_id: int, intervals: list[Interval]
) -> None:
    with conn:
        conn.execute("DELETE FROM intervals WHERE recording_id = ?", (recording_id,))
        conn.executemany(
            "INSERT INTO intervals (recording_id, kind, start_ms, end_ms) VALUES (?, ?, ?, ?)",
            [(recording_id, i.kind, i.start_ms, i.end_ms) for i in intervals],
        )


def get_intervals(conn: sqlite3.Connection, recording_id: int) -> list[Interval]:
    rows = conn.execute(
        "SELECT kind, start_ms, end_ms FROM intervals WHERE recording_id = ? ORDER BY start_ms",
        (recording_id,),
    ).fetchall()
    return [Interval(kind=k, start_ms=s, end_ms=e) for k, s, e in rows]


def replace_nuclei(conn: sqlite3.Connection, recording_id: int, times_ms: list[int]) -> None:
    with conn:
        conn.execute("DELETE FROM syllable_nuclei WHERE recording_id = ?", (recording_id,))
        conn.executemany(
            "INSERT INTO syllable_nuclei (recording_id, time_ms) VALUES (?, ?)",
            [(recording_id, t) for t in times_ms],
        )


def get_nuclei(conn: sqlite3.Connection, recording_id: int) -> list[int]:
    rows = conn.execute(
        "SELECT time_ms FROM syllable_nuclei WHERE recording_id = ? ORDER BY time_ms",
        (recording_id,),
    ).fetchall()
    return [t for (t,) in rows]


def get_recording(conn: sqlite3.Connection, recording_id: int) -> Recording | None:
    row = conn.execute(
        "SELECT id, session_id, wav_path, sample_rate, duration_ms, capture_meta"
        " FROM recordings WHERE id = ?",
        (recording_id,),
    ).fetchone()
    return Recording(*row) if row else None
