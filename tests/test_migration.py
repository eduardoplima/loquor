"""Opening a pre-pivot database upgrades it to the three-mode schema without losing data.

The fixture is the M6 schema verbatim: no `language` column, two-mode CHECK. That is the
shape of the owner's real database (language was later added by ALTER, without its CHECK).
"""

import sqlite3
from pathlib import Path

import pytest

from loquor.db import connect

M6_SCHEMA = (Path(__file__).parent / "fixtures" / "schema_m6.sql").read_text()


@pytest.fixture
def old_db(tmp_path: Path) -> Path:
    path = tmp_path / "loquor.db"
    conn = sqlite3.connect(path, isolation_level=None)
    conn.executescript(M6_SCHEMA)
    conn.execute("INSERT INTO texts VALUES (1, 'Fox', 'the quick brown fox', NULL, 't0')")
    conn.execute("INSERT INTO prompts VALUES (1, 'Meal', 'Describe a meal.', NULL, 't0')")
    conn.execute(
        "INSERT INTO sessions VALUES (1, 'read_aloud', 250, 't1', NULL, 1, NULL),"
        " (2, 'spontaneous', 300, 't2', NULL, NULL, 1)"
    )
    conn.execute(
        "INSERT INTO recordings VALUES (1, 1, 'a.wav', 16000, 1000, NULL),"
        " (2, 2, 'b.wav', 16000, 2000, NULL)"
    )
    conn.execute("INSERT INTO intervals VALUES (1, 2, 'speech', 0, 900)")
    conn.execute("INSERT INTO syllable_nuclei VALUES (1, 2, 120)")
    conn.execute(
        "INSERT INTO reading_words VALUES (1, 1, 0, 'match', 0, 'the', 'the', 0, 90, 0.9)"
    )
    conn.execute(
        "INSERT INTO transcript_words VALUES (1, 2, 0, 'hello', 0, 400, 2, 'cmudict', '0', 0)"
    )
    conn.close()
    return path


def _sessions_sql(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'sessions'").fetchone()
    return str(row[0])


def test_existing_rows_survive_the_rebuild(old_db: Path) -> None:
    conn = connect(old_db)
    sessions = conn.execute(
        "SELECT id, mode, pause_threshold_ms, created_at, text_id, prompt_id, language"
        " FROM sessions ORDER BY id"
    ).fetchall()
    assert sessions == [
        (1, "read_aloud", 250, "t1", 1, None, "en"),
        (2, "spontaneous", 300, "t2", None, 1, "en"),
    ]
    for table in ("recordings", "intervals", "syllable_nuclei", "reading_words",
                  "transcript_words", "texts", "prompts"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] >= 1, table
    conn.close()


def test_recordings_still_reference_the_live_sessions_table(old_db: Path) -> None:
    conn = connect(old_db)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    recordings_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'recordings'"
    ).fetchone()[0]
    assert "REFERENCES sessions(id)" in recordings_sql
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO recordings VALUES (9, 999, 'x.wav', 16000, 1, NULL)")
    conn.close()


def test_upgraded_database_accepts_a_dialogue_session(old_db: Path) -> None:
    conn = connect(old_db)
    conn.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, game_status)"
        " VALUES ('dialogue', 250, 't3', 'ongoing')"
    )
    conn.close()


def test_upgraded_database_still_rejects_an_unknown_mode(old_db: Path) -> None:
    conn = connect(old_db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO sessions (mode, pause_threshold_ms, created_at)"
            " VALUES ('overall', 250, 't3')"
        )
    conn.close()


def test_rebuild_restores_the_language_check_the_alter_migration_lost(old_db: Path) -> None:
    conn = connect(old_db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO sessions (mode, pause_threshold_ms, created_at, language)"
            " VALUES ('spontaneous', 250, 't3', 'de')"
        )
    conn.close()


def test_a_backup_of_the_old_database_is_written_before_the_rebuild(old_db: Path) -> None:
    connect(old_db).close()
    backup = old_db.with_name("loquor.pre-dialogue.bak.db")
    assert backup.exists()
    old = sqlite3.connect(backup)
    assert "'dialogue'" not in _sessions_sql(old)
    assert old.execute("SELECT count(*) FROM sessions").fetchone()[0] == 2
    old.close()


def test_second_open_does_not_rebuild_again(old_db: Path) -> None:
    connect(old_db).close()
    backup = old_db.with_name("loquor.pre-dialogue.bak.db")
    backup.unlink()
    conn = connect(old_db)
    assert not backup.exists()
    assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 2
    conn.close()


def test_fresh_database_needs_no_rebuild(tmp_path: Path) -> None:
    connect(tmp_path / "fresh.db").close()
    assert not (tmp_path / "loquor.pre-dialogue.bak.db").exists()
