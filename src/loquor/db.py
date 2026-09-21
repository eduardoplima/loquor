import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from loquor.modea.pipeline import ReadingWord
from loquor.modeb.pipeline import SpokenWord
from loquor.models import Interval, Language, Mode, PromptItem, Recording, Session, TextItem

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('read_aloud', 'spontaneous')),
    pause_threshold_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    config_snapshot TEXT,
    text_id INTEGER REFERENCES texts(id),
    prompt_id INTEGER REFERENCES prompts(id),
    language TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr')),
    CHECK (text_id IS NULL OR mode = 'read_aloud'),
    CHECK (prompt_id IS NULL OR mode = 'spontaneous')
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

CREATE TABLE IF NOT EXISTS reading_words (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    position INTEGER NOT NULL,
    op TEXT NOT NULL CHECK (op IN ('match', 'substitute', 'skip', 'insert')),
    ref_index INTEGER,
    ref_word TEXT,
    spoken_word TEXT,
    start_ms INTEGER,
    end_ms INTEGER,
    confidence REAL
);
CREATE INDEX IF NOT EXISTS idx_reading_words_recording ON reading_words(recording_id);

CREATE TABLE IF NOT EXISTS texts (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    difficulty TEXT,
    created_at TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr'))
);

CREATE TABLE IF NOT EXISTS prompts (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    difficulty TEXT,
    created_at TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr'))
);

CREATE TABLE IF NOT EXISTS transcript_words (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    position INTEGER NOT NULL,
    word TEXT NOT NULL,
    start_ms INTEGER,
    end_ms INTEGER,
    syllables INTEGER NOT NULL,
    syllable_method TEXT NOT NULL CHECK (syllable_method IN ('cmudict', 'rule', 'none')),
    punct_label TEXT NOT NULL DEFAULT '0',
    is_clause_start INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_transcript_words_recording ON transcript_words(recording_id);

CREATE TABLE IF NOT EXISTS pronunciation_assessments (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    created_at TEXT NOT NULL,
    model_version TEXT NOT NULL,
    transcript TEXT NOT NULL,
    result_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pronunciation_assessments_recording
    ON pronunciation_assessments(recording_id, id DESC);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    # Single-user local app: endpoints run in a threadpool, SQLite serializes writes.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Migrations-lite: add columns that CREATE TABLE IF NOT EXISTS won't add."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(transcript_words)")}
    if "punct_label" not in existing:
        conn.execute(
            "ALTER TABLE transcript_words ADD COLUMN punct_label TEXT NOT NULL DEFAULT '0'"
        )
    if "is_clause_start" not in existing:
        conn.execute(
            "ALTER TABLE transcript_words ADD COLUMN is_clause_start INTEGER NOT NULL DEFAULT 0"
        )
    for table in ("sessions", "texts", "prompts"):
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if "language" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN language TEXT NOT NULL DEFAULT 'en'")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def create_session(
    conn: sqlite3.Connection,
    mode: Mode,
    pause_threshold_ms: int,
    config_snapshot: str | None = None,
    text_id: int | None = None,
    prompt_id: int | None = None,
    language: str = "en",
) -> int:
    cur = conn.execute(
        "INSERT INTO sessions"
        " (mode, pause_threshold_ms, created_at, config_snapshot, text_id, prompt_id, language)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (mode, pause_threshold_ms, _now(), config_snapshot, text_id, prompt_id, language),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


_SESSION_COLS = (
    "id, mode, pause_threshold_ms, created_at, config_snapshot, text_id, prompt_id, language"
)


def get_session(conn: sqlite3.Connection, session_id: int) -> Session | None:
    row = conn.execute(
        f"SELECT {_SESSION_COLS} FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    return Session(*row) if row else None


def list_sessions(conn: sqlite3.Connection) -> list[Session]:
    rows = conn.execute(f"SELECT {_SESSION_COLS} FROM sessions ORDER BY id").fetchall()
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


def create_text(
    conn: sqlite3.Connection, title: str, body: str, difficulty: str | None,
    language: str = "en",
) -> int:
    cur = conn.execute(
        "INSERT INTO texts (title, body, difficulty, created_at, language) VALUES (?, ?, ?, ?, ?)",
        (title, body, difficulty, _now(), language),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_text(conn: sqlite3.Connection, text_id: int) -> TextItem | None:
    row = conn.execute(
        "SELECT id, title, body, difficulty, created_at, language FROM texts WHERE id = ?",
        (text_id,),
    ).fetchone()
    return TextItem(*row) if row else None


def list_texts(conn: sqlite3.Connection, language: Language | None = None) -> list[TextItem]:
    query = "SELECT id, title, body, difficulty, created_at, language FROM texts"
    params: tuple[object, ...] = ()
    if language is not None:
        query += " WHERE language = ?"
        params = (language,)
    rows = conn.execute(query + " ORDER BY id", params).fetchall()
    return [TextItem(*row) for row in rows]


def delete_text(conn: sqlite3.Connection, text_id: int) -> bool:
    cur = conn.execute("DELETE FROM texts WHERE id = ?", (text_id,))
    return cur.rowcount > 0


def create_prompt(
    conn: sqlite3.Connection, title: str, body: str, difficulty: str | None,
    language: str = "en",
) -> int:
    cur = conn.execute(
        "INSERT INTO prompts"
        " (title, body, difficulty, created_at, language) VALUES (?, ?, ?, ?, ?)",
        (title, body, difficulty, _now(), language),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_prompt(conn: sqlite3.Connection, prompt_id: int) -> PromptItem | None:
    row = conn.execute(
        "SELECT id, title, body, difficulty, created_at, language FROM prompts WHERE id = ?",
        (prompt_id,),
    ).fetchone()
    return PromptItem(*row) if row else None


def list_prompts(conn: sqlite3.Connection, language: Language | None = None) -> list[PromptItem]:
    query = "SELECT id, title, body, difficulty, created_at, language FROM prompts"
    params: tuple[object, ...] = ()
    if language is not None:
        query += " WHERE language = ?"
        params = (language,)
    rows = conn.execute(query + " ORDER BY id", params).fetchall()
    return [PromptItem(*row) for row in rows]


def delete_prompt(conn: sqlite3.Connection, prompt_id: int) -> bool:
    cur = conn.execute("DELETE FROM prompts WHERE id = ?", (prompt_id,))
    return cur.rowcount > 0


def replace_transcript_words(
    conn: sqlite3.Connection, recording_id: int, rows: list[SpokenWord]
) -> None:
    with conn:
        conn.execute("DELETE FROM transcript_words WHERE recording_id = ?", (recording_id,))
        conn.executemany(
            "INSERT INTO transcript_words"
            " (recording_id, position, word, start_ms, end_ms, syllables, syllable_method,"
            "  punct_label, is_clause_start)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (recording_id, r.position, r.text, r.start_ms, r.end_ms, r.syllables,
                 r.syllable_method, r.punct_label, int(r.is_clause_start))
                for r in rows
            ],
        )


def get_transcript_words(conn: sqlite3.Connection, recording_id: int) -> list[SpokenWord]:
    rows = conn.execute(
        "SELECT position, word, start_ms, end_ms, syllables, syllable_method,"
        " punct_label, is_clause_start"
        " FROM transcript_words WHERE recording_id = ? ORDER BY position",
        (recording_id,),
    ).fetchall()
    return [
        SpokenWord(
            position=r[0],
            text=r[1],
            start_ms=r[2],
            end_ms=r[3],
            syllables=r[4],
            syllable_method=r[5],
            punct_label=r[6],
            is_clause_start=bool(r[7]),
        )
        for r in rows
    ]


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


def replace_reading_words(
    conn: sqlite3.Connection, recording_id: int, rows: list[ReadingWord]
) -> None:
    with conn:
        conn.execute("DELETE FROM reading_words WHERE recording_id = ?", (recording_id,))
        conn.executemany(
            "INSERT INTO reading_words"
            " (recording_id, position, op, ref_index, ref_word, spoken_word,"
            "  start_ms, end_ms, confidence)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    recording_id,
                    r.position,
                    r.op,
                    r.ref_index,
                    r.ref_word,
                    r.spoken_word,
                    r.start_ms,
                    r.end_ms,
                    r.confidence,
                )
                for r in rows
            ],
        )


def get_reading_words(conn: sqlite3.Connection, recording_id: int) -> list[ReadingWord]:
    rows = conn.execute(
        "SELECT position, op, ref_index, ref_word, spoken_word, start_ms, end_ms, confidence"
        " FROM reading_words WHERE recording_id = ? ORDER BY position",
        (recording_id,),
    ).fetchall()
    return [ReadingWord(*row) for row in rows]


def list_recordings_by_mode(
    conn: sqlite3.Connection, mode: Mode
) -> list[tuple[Recording, Session]]:
    """All recordings of one mode with their sessions, ordered by session creation.

    The mode filter lives here, at the query layer: trend data for one mode can never
    include the other mode's recordings.
    """
    rows = conn.execute(
        "SELECT r.id, r.session_id, r.wav_path, r.sample_rate, r.duration_ms, r.capture_meta,"
        f"       {', '.join('s.' + c for c in _SESSION_COLS.split(', '))}"
        " FROM recordings r JOIN sessions s ON s.id = r.session_id"
        " WHERE s.mode = ? ORDER BY s.created_at, r.id",
        (mode,),
    ).fetchall()
    return [(Recording(*row[:6]), Session(*row[6:])) for row in rows]


def get_recording(conn: sqlite3.Connection, recording_id: int) -> Recording | None:
    row = conn.execute(
        "SELECT id, session_id, wav_path, sample_rate, duration_ms, capture_meta"
        " FROM recordings WHERE id = ?",
        (recording_id,),
    ).fetchone()
    return Recording(*row) if row else None


def get_latest_recording_for_session(
    conn: sqlite3.Connection, session_id: int
) -> Recording | None:
    row = conn.execute(
        "SELECT id, session_id, wav_path, sample_rate, duration_ms, capture_meta "
        "FROM recordings WHERE session_id = ? ORDER BY id DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return Recording(*row) if row else None


def save_pronunciation_assessment(
    conn: sqlite3.Connection, recording_id: int, result: dict[str, object]
) -> int:
    cur = conn.execute(
        "INSERT INTO pronunciation_assessments"
        " (recording_id, created_at, model_version, transcript, result_json)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            recording_id,
            _now(),
            str(result["model_version"]),
            str(result["transcript"]),
            json.dumps(result, ensure_ascii=False),
        ),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_latest_pronunciation_assessment(
    conn: sqlite3.Connection, recording_id: int
) -> dict[str, object] | None:
    row = conn.execute(
        "SELECT result_json FROM pronunciation_assessments "
        "WHERE recording_id = ? ORDER BY id DESC LIMIT 1",
        (recording_id,),
    ).fetchone()
    return json.loads(row[0]) if row else None
