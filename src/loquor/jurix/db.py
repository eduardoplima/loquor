"""The JURIX drills' own SQLite file: one row per recorded attempt at a drill item.

Kept apart from the app and rehearsal databases: these scores are scripted read-aloud with
phoneme scoring, a separate axis from every drill mode and from the game."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from loquor.db import open_connection

SCHEMA = """
CREATE TABLE IF NOT EXISTS jurix_attempts (
    id INTEGER PRIMARY KEY,
    item_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('term', 'number', 'sentence')),
    source TEXT NOT NULL,
    display TEXT NOT NULL,
    spoken TEXT NOT NULL,
    created_at TEXT NOT NULL,
    wav_path TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    model_version TEXT NOT NULL,
    -- Mean of the scored words' scores; NULL when no word was scored.
    score REAL,
    -- The full AssessmentResult (per word, per phone): nothing is kept only as an aggregate.
    result_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jurix_attempts_item ON jurix_attempts(item_id);
"""


@dataclass(frozen=True)
class Attempt:
    id: int
    item_id: str
    kind: str
    source: str
    display: str
    spoken: str
    created_at: str
    wav_path: str
    duration_ms: int
    model_version: str
    score: float | None
    result_json: str


@dataclass(frozen=True)
class ItemSummary:
    item_id: str
    attempts: int
    last_score: float | None
    best_score: float | None
    last_attempt_id: int


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the JURIX database, creating its schema if needed."""
    conn = open_connection(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def insert_attempt(
    conn: sqlite3.Connection,
    *,
    item_id: str,
    kind: str,
    source: str,
    display: str,
    spoken: str,
    wav_path: str,
    duration_ms: int,
    model_version: str,
    score: float | None,
    result_json: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO jurix_attempts (item_id, kind, source, display, spoken, created_at,"
        " wav_path, duration_ms, model_version, score, result_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (item_id, kind, source, display, spoken, _now(), wav_path, duration_ms,
         model_version, score, result_json),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_attempt(conn: sqlite3.Connection, attempt_id: int) -> Attempt | None:
    row = conn.execute("SELECT * FROM jurix_attempts WHERE id = ?", (attempt_id,)).fetchone()
    return Attempt(**dict(row)) if row is not None else None


def item_summaries(
    conn: sqlite3.Connection, item_ids: Sequence[str]
) -> dict[str, ItemSummary]:
    """Attempt count, last and best score and last attempt id, for the items that have
    attempts. `last` is the newest attempt by id, whether or not it was scored."""
    if not item_ids:
        return {}
    marks = ",".join("?" * len(item_ids))
    rows = conn.execute(
        f"SELECT a.item_id AS item_id, g.n AS n, g.best AS best, a.id AS last_id,"
        f" a.score AS last_score FROM jurix_attempts a JOIN ("
        f"SELECT item_id, COUNT(*) AS n, MAX(score) AS best, MAX(id) AS last_id"
        f" FROM jurix_attempts WHERE item_id IN ({marks}) GROUP BY item_id) g"
        f" ON a.id = g.last_id",
        tuple(item_ids),
    ).fetchall()
    return {
        r["item_id"]: ItemSummary(r["item_id"], r["n"], r["last_score"], r["best"], r["last_id"])
        for r in rows
    }


def result_rows(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    """Every attempt's `(id, result_json)` oldest first: what weak words are computed from."""
    rows = conn.execute("SELECT id, result_json FROM jurix_attempts ORDER BY id").fetchall()
    return [(r["id"], r["result_json"]) for r in rows]
