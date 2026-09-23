import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from loquor.modea.pipeline import ReadingWord
from loquor.modeb.pipeline import SpokenWord
from loquor.models import (
    AnalysisStatus,
    Character,
    DrillMode,
    GameStatus,
    Interval,
    Language,
    Mode,
    PromptItem,
    Recording,
    Scenario,
    ScenarioSpec,
    Session,
    TextItem,
    Turn,
    TurnOutcome,
    TurnSegment,
)

# One definition for fresh databases and for the rebuild of pre-dialogue ones. Game state
# lives only on dialogue sessions, and every dialogue session has it: the third mode is as
# structural as the first two.
_SESSIONS_COLUMNS = """(
    id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('read_aloud', 'spontaneous', 'dialogue')),
    pause_threshold_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    config_snapshot TEXT,
    text_id INTEGER REFERENCES texts(id),
    prompt_id INTEGER REFERENCES prompts(id),
    language TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr')),
    scenario_id INTEGER REFERENCES scenarios(id),
    game_status TEXT CHECK (
        game_status IN ('ongoing', 'resolved', 'failed', 'turn_cap', 'abandoned')
    ),
    CHECK (text_id IS NULL OR mode = 'read_aloud'),
    CHECK (prompt_id IS NULL OR mode = 'spontaneous'),
    CHECK (scenario_id IS NULL OR mode = 'dialogue'),
    CHECK ((mode = 'dialogue') = (game_status IS NOT NULL))
)"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS sessions {_SESSIONS_COLUMNS};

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

CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'fr')),
    setting TEXT NOT NULL,
    player_role TEXT NOT NULL,
    goal TEXT NOT NULL,
    characters_json TEXT NOT NULL,
    max_player_turns INTEGER NOT NULL DEFAULT 14 CHECK (max_player_turns BETWEEN 6 AND 20),
    seed_key TEXT UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    turn_index INTEGER NOT NULL,
    speaker_kind TEXT NOT NULL CHECK (speaker_kind IN ('gm', 'player')),
    created_at TEXT NOT NULL,
    recording_id INTEGER REFERENCES recordings(id),
    outcome TEXT CHECK (outcome IN ('spoken', 'no_speech')),
    text TEXT,
    asr_words_json TEXT,
    analysis_status TEXT CHECK (
        analysis_status IN ('pending', 'running', 'done', 'failed', 'skipped')
    ),
    analysis_error TEXT,
    pre_record_gap_ms INTEGER,
    replay_count INTEGER NOT NULL DEFAULT 0,
    scene_status TEXT CHECK (scene_status IN ('ongoing', 'resolved', 'failed')),
    gm_raw_json TEXT,
    UNIQUE (session_id, turn_index),
    CHECK ((speaker_kind = 'player') = (recording_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS turn_segments (
    id INTEGER PRIMARY KEY,
    turn_id INTEGER NOT NULL REFERENCES turns(id),
    segment_index INTEGER NOT NULL,
    speaker TEXT NOT NULL,
    text TEXT NOT NULL,
    voice TEXT NOT NULL,
    audio_path TEXT,
    duration_ms INTEGER,
    UNIQUE (turn_id, segment_index)
);
"""


def open_connection(path: Path | str) -> sqlite3.Connection:
    """A connection to an already-initialised database: pragmas only, no schema work.

    The background analysis worker opens its own. Sharing the app's autocommit connection
    across threads would let the worker's statements interleave with a request's."""
    # Single-user local app: endpoints run in a threadpool, SQLite serializes writes.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")  # wait out the other connection's write
    return conn


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the database, creating or upgrading its schema. Once per process."""
    conn = open_connection(path)
    conn.executescript(SCHEMA)
    _migrate(conn)
    _rebuild_sessions_if_needed(conn, Path(path))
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


_REBUILD_COPIED_COLS = (
    "id, mode, pause_threshold_ms, created_at, config_snapshot, text_id, prompt_id, language"
)


def _rebuild_sessions_if_needed(conn: sqlite3.Connection, db_path: Path) -> None:
    """Upgrade a pre-dialogue `sessions` table. SQLite cannot alter a CHECK, so the table
    is rebuilt: create new, copy, drop old, rename new. That order matters: renaming the
    old table first would make SQLite repoint recordings.session_id at it.

    The mode CHECK in the stored DDL is the version marker, which keeps this idempotent.
    """
    ddl = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'sessions'").fetchone()[0]
    if "'dialogue'" in ddl:
        return
    unknown = conn.execute(
        "SELECT count(*) FROM sessions WHERE language NOT IN ('en', 'fr')"
    ).fetchone()[0]
    if unknown:
        raise RuntimeError(f"{unknown} session(s) have an unsupported language; not migrating")

    backup = sqlite3.connect(db_path.with_name("loquor.pre-dialogue.bak.db"))
    try:
        conn.backup(backup)  # WAL-safe, unlike copying the file
    finally:
        backup.close()

    conn.execute("PRAGMA foreign_keys = OFF")  # only takes effect outside a transaction
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(f"CREATE TABLE sessions_new {_SESSIONS_COLUMNS}")
            conn.execute(
                f"INSERT INTO sessions_new ({_REBUILD_COPIED_COLS})"
                f" SELECT {_REBUILD_COPIED_COLS} FROM sessions"
            )
            conn.execute("DROP TABLE sessions")
            conn.execute("ALTER TABLE sessions_new RENAME TO sessions")
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(f"sessions rebuild broke foreign keys: {violations}")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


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
    "id, mode, pause_threshold_ms, created_at, config_snapshot, text_id, prompt_id, language,"
    " scenario_id, game_status"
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
    conn: sqlite3.Connection, mode: DrillMode
) -> list[tuple[Recording, Session]]:
    """All recordings of one drill mode with their sessions, ordered by session creation.

    The mode filter lives here, at the query layer: trend data for one mode can never
    include another mode's recordings. Dialogue is not a valid argument: its trend points
    are per game session, reached through list_dialogue_sessions.
    """
    rows = conn.execute(
        "SELECT r.id, r.session_id, r.wav_path, r.sample_rate, r.duration_ms, r.capture_meta,"
        f"       {', '.join('s.' + c for c in _SESSION_COLS.split(', '))}"
        " FROM recordings r JOIN sessions s ON s.id = r.session_id"
        " WHERE s.mode = ? ORDER BY s.created_at, r.id",
        (mode,),
    ).fetchall()
    return [(Recording(*row[:6]), Session(*row[6:])) for row in rows]


def list_dialogue_sessions(conn: sqlite3.Connection) -> list[Session]:
    """Game sessions only, oldest first. The dialogue counterpart of
    list_recordings_by_mode: the mode filter is in the query, not in the caller."""
    rows = conn.execute(
        f"SELECT {_SESSION_COLS} FROM sessions WHERE mode = 'dialogue' ORDER BY created_at, id"
    ).fetchall()
    return [Session(*row) for row in rows]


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


# --- scenarios ---------------------------------------------------------------------------

_SCENARIO_COLS = (
    "id, title, language, setting, player_role, goal, characters_json, max_player_turns,"
    " seed_key, created_at"
)


def _scenario(row: tuple[Any, ...]) -> Scenario:
    sid, title, language, setting, role, goal, characters_json, max_turns, seed_key, created = row
    characters = tuple(Character(**c) for c in json.loads(characters_json))
    spec = ScenarioSpec(title, language, setting, role, goal, characters, max_turns)
    return Scenario(sid, spec, seed_key, created)


def create_scenario(
    conn: sqlite3.Connection, spec: ScenarioSpec, seed_key: str | None = None
) -> int:
    """Insert a scenario and return its id. A seed that is already there is left alone and
    its existing id returned, so seeding at every start is safe."""
    if seed_key is not None:
        row = conn.execute("SELECT id FROM scenarios WHERE seed_key = ?", (seed_key,)).fetchone()
        if row:
            return int(row[0])
    cur = conn.execute(
        "INSERT INTO scenarios (title, language, setting, player_role, goal, characters_json,"
        " max_player_turns, seed_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            spec.title, spec.language, spec.setting, spec.player_role, spec.goal,
            json.dumps([asdict(c) for c in spec.characters], ensure_ascii=False),
            spec.max_player_turns, seed_key, _now(),
        ),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_scenario(conn: sqlite3.Connection, scenario_id: int) -> Scenario | None:
    row = conn.execute(
        f"SELECT {_SCENARIO_COLS} FROM scenarios WHERE id = ?", (scenario_id,)
    ).fetchone()
    return _scenario(row) if row else None


def list_scenarios(conn: sqlite3.Connection, language: Language | None = None) -> list[Scenario]:
    query = f"SELECT {_SCENARIO_COLS} FROM scenarios"
    params: tuple[object, ...] = ()
    if language is not None:
        query += " WHERE language = ?"
        params = (language,)
    return [_scenario(row) for row in conn.execute(query + " ORDER BY id", params).fetchall()]


def delete_scenario(
    conn: sqlite3.Connection, scenario_id: int
) -> Literal["deleted", "missing", "seed"]:
    """Shipped seeds stay. Sessions that played a deleted scenario keep their own snapshot of
    it in config_snapshot, so they are detached rather than blocking the delete."""
    row = conn.execute("SELECT seed_key FROM scenarios WHERE id = ?", (scenario_id,)).fetchone()
    if row is None:
        return "missing"
    if row[0] is not None:
        return "seed"
    conn.execute("UPDATE sessions SET scenario_id = NULL WHERE scenario_id = ?", (scenario_id,))
    conn.execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,))
    return "deleted"


# --- game sessions and turns ---------------------------------------------------------------


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """The connection is in autocommit mode, where `with conn:` opens nothing. Rows that
    must appear together (a GM turn and its segments) go through this."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def create_game_session(
    conn: sqlite3.Connection,
    scenario_id: int,
    language: str,
    pause_threshold_ms: int,
    config_snapshot: str,
) -> int:
    cur = conn.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, config_snapshot, language,"
        " scenario_id, game_status) VALUES ('dialogue', ?, ?, ?, ?, ?, 'ongoing')",
        (pause_threshold_ms, _now(), config_snapshot, language, scenario_id),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def set_game_status(conn: sqlite3.Connection, session_id: int, status: GameStatus) -> None:
    conn.execute(
        "UPDATE sessions SET game_status = ? WHERE id = ? AND mode = 'dialogue'",
        (status, session_id),
    )


_TURN_COLS = (
    "id, session_id, turn_index, speaker_kind, created_at, recording_id, outcome, text,"
    " asr_words_json, analysis_status, analysis_error, pre_record_gap_ms, replay_count,"
    " scene_status, gm_raw_json"
)
_SEGMENT_COLS = "id, turn_id, segment_index, speaker, text, voice, audio_path, duration_ms"


def _next_turn_index(conn: sqlite3.Connection, session_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(turn_index), -1) + 1 FROM turns WHERE session_id = ?", (session_id,)
    ).fetchone()
    return int(row[0])


def create_gm_turn(
    conn: sqlite3.Connection,
    session_id: int,
    scene_status: str,
    gm_raw_json: str,
    segments: list[tuple[str, str, str]],
) -> int:
    """A GM turn and its (speaker, text, voice) segments, together or not at all."""
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO turns (session_id, turn_index, speaker_kind, created_at, scene_status,"
            " gm_raw_json) VALUES (?, ?, 'gm', ?, ?, ?)",
            (session_id, _next_turn_index(conn, session_id), _now(), scene_status, gm_raw_json),
        )
        turn_id = cur.lastrowid
        assert turn_id is not None
        conn.executemany(
            "INSERT INTO turn_segments (turn_id, segment_index, speaker, text, voice)"
            " VALUES (?, ?, ?, ?, ?)",
            [(turn_id, i, *segment) for i, segment in enumerate(segments)],
        )
    return turn_id


def create_player_turn(
    conn: sqlite3.Connection,
    session_id: int,
    recording_id: int,
    outcome: TurnOutcome,
    text: str | None,
    asr_words_json: str | None,
    analysis_status: AnalysisStatus,
    pre_record_gap_ms: int | None,
    replay_count: int,
) -> int:
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO turns (session_id, turn_index, speaker_kind, created_at, recording_id,"
            " outcome, text, asr_words_json, analysis_status, pre_record_gap_ms, replay_count)"
            " VALUES (?, ?, 'player', ?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, _next_turn_index(conn, session_id), _now(), recording_id, outcome, text,
             asr_words_json, analysis_status, pre_record_gap_ms, replay_count),
        )
    assert cur.lastrowid is not None
    return cur.lastrowid


def get_turn(conn: sqlite3.Connection, turn_id: int) -> Turn | None:
    row = conn.execute(f"SELECT {_TURN_COLS} FROM turns WHERE id = ?", (turn_id,)).fetchone()
    return Turn(*row) if row else None


def get_turn_for_recording(conn: sqlite3.Connection, recording_id: int) -> Turn | None:
    row = conn.execute(
        f"SELECT {_TURN_COLS} FROM turns WHERE recording_id = ?", (recording_id,)
    ).fetchone()
    return Turn(*row) if row else None


def list_turns(conn: sqlite3.Connection, session_id: int) -> list[Turn]:
    rows = conn.execute(
        f"SELECT {_TURN_COLS} FROM turns WHERE session_id = ? ORDER BY turn_index", (session_id,)
    ).fetchall()
    return [Turn(*row) for row in rows]


def list_turns_by_analysis_status(
    conn: sqlite3.Connection, statuses: tuple[AnalysisStatus, ...], session_id: int | None = None
) -> list[Turn]:
    marks = ", ".join("?" for _ in statuses)
    query = f"SELECT {_TURN_COLS} FROM turns WHERE analysis_status IN ({marks})"
    params: tuple[object, ...] = statuses
    if session_id is not None:
        query += " AND session_id = ?"
        params = (*statuses, session_id)
    return [Turn(*row) for row in conn.execute(query + " ORDER BY id", params).fetchall()]


def set_turn_analysis(
    conn: sqlite3.Connection, turn_id: int, status: AnalysisStatus, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE turns SET analysis_status = ?, analysis_error = ? WHERE id = ?",
        (status, error, turn_id),
    )


def list_segments(conn: sqlite3.Connection, turn_id: int) -> list[TurnSegment]:
    rows = conn.execute(
        f"SELECT {_SEGMENT_COLS} FROM turn_segments WHERE turn_id = ? ORDER BY segment_index",
        (turn_id,),
    ).fetchall()
    return [TurnSegment(*row) for row in rows]


def get_segment(conn: sqlite3.Connection, segment_id: int) -> TurnSegment | None:
    row = conn.execute(
        f"SELECT {_SEGMENT_COLS} FROM turn_segments WHERE id = ?", (segment_id,)
    ).fetchone()
    return TurnSegment(*row) if row else None


def set_segment_audio(
    conn: sqlite3.Connection, segment_id: int, audio_path: str, duration_ms: int
) -> None:
    conn.execute(
        "UPDATE turn_segments SET audio_path = ?, duration_ms = ? WHERE id = ?",
        (audio_path, duration_ms, segment_id),
    )
