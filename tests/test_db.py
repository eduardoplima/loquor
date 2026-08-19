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


def test_intervals_round_trip(db) -> None:  # type: ignore[no-untyped-def]
    from loquor.db import create_recording, get_intervals, replace_intervals
    from loquor.models import Interval

    session_id = create_session(db, mode="spontaneous", pause_threshold_ms=250)
    rec_id = create_recording(db, session_id, "/tmp/x.wav", 16000, 4000, None)
    intervals = [
        Interval(kind="silence", start_ms=0, end_ms=300),
        Interval(kind="speech", start_ms=300, end_ms=1500),
        Interval(kind="silence", start_ms=1500, end_ms=4000),
    ]
    replace_intervals(db, rec_id, intervals)
    assert get_intervals(db, rec_id) == intervals

    # replace is idempotent, not additive: re-analysis must not duplicate rows
    replace_intervals(db, rec_id, intervals)
    assert get_intervals(db, rec_id) == intervals


def test_syllable_nuclei_round_trip(db) -> None:  # type: ignore[no-untyped-def]
    from loquor.db import create_recording, get_nuclei, replace_nuclei

    session_id = create_session(db, mode="read_aloud", pause_threshold_ms=250)
    rec_id = create_recording(db, session_id, "/tmp/x.wav", 16000, 4000, None)
    replace_nuclei(db, rec_id, [380, 1277, 1501])
    assert get_nuclei(db, rec_id) == [380, 1277, 1501]
    replace_nuclei(db, rec_id, [380, 1277, 1501])
    assert get_nuclei(db, rec_id) == [380, 1277, 1501]


def test_reading_words_round_trip(db) -> None:  # type: ignore[no-untyped-def]
    from loquor.db import create_recording, get_reading_words, replace_reading_words
    from loquor.modea.pipeline import ReadingWord

    session_id = create_session(db, mode="read_aloud", pause_threshold_ms=250)
    rec_id = create_recording(db, session_id, "/tmp/x.wav", 16000, 4000, None)
    rows = [
        ReadingWord(0, "match", 0, "The", "the", 10, 200, 0.9),
        ReadingWord(1, "skip", 1, "big", None, None, None, None),
        ReadingWord(2, "insert", None, None, "um", 210, 300, None),
    ]
    replace_reading_words(db, rec_id, rows)
    assert get_reading_words(db, rec_id) == rows
    replace_reading_words(db, rec_id, rows)
    assert get_reading_words(db, rec_id) == rows
