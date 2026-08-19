"""Schema-level guarantees: the mode discriminator is enforced by SQLite itself."""

from pathlib import Path

import pytest

from loquor.db import connect, create_session, get_session


@pytest.fixture
def db(tmp_path: Path):  # type: ignore[no-untyped-def]
    conn = connect(tmp_path / "test.db")
    yield conn
    conn.close()


def test_create_session_stores_mode_and_threshold(db) -> None:  # type: ignore[no-untyped-def]
    session_id = create_session(db, mode="read_aloud", pause_threshold_ms=250)
    row = get_session(db, session_id)
    assert row is not None
    assert row.mode == "read_aloud"
    assert row.pause_threshold_ms == 250


def test_spontaneous_mode_accepted(db) -> None:  # type: ignore[no-untyped-def]
    session_id = create_session(db, mode="spontaneous", pause_threshold_ms=250)
    row = get_session(db, session_id)
    assert row is not None
    assert row.mode == "spontaneous"


def test_invalid_mode_rejected_by_schema(db) -> None:  # type: ignore[no-untyped-def]
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO sessions (mode, pause_threshold_ms, created_at) VALUES (?, ?, ?)",
            ("overall", 250, "2026-08-18T00:00:00Z"),
        )


def test_null_mode_rejected_by_schema(db) -> None:  # type: ignore[no-untyped-def]
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO sessions (mode, pause_threshold_ms, created_at) VALUES (?, ?, ?)",
            (None, 250, "2026-08-18T00:00:00Z"),
        )


def test_connect_enables_foreign_keys(db) -> None:  # type: ignore[no-untyped-def]
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
