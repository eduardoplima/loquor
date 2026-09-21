"""Schema-level guarantees: the mode discriminator is enforced by SQLite itself."""

import sqlite3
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


def _dialogue_session(db) -> int:  # type: ignore[no-untyped-def]
    cur = db.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, game_status)"
        " VALUES ('dialogue', 250, 't', 'ongoing')"
    )
    return int(cur.lastrowid)


def test_dialogue_session_requires_a_game_status(db) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO sessions (mode, pause_threshold_ms, created_at)"
            " VALUES ('dialogue', 250, 't')"
        )


def test_drill_session_cannot_carry_game_state(db) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO sessions (mode, pause_threshold_ms, created_at, game_status)"
            " VALUES ('spontaneous', 250, 't', 'ongoing')"
        )


def test_player_turn_requires_a_recording(db) -> None:  # type: ignore[no-untyped-def]
    sid = _dialogue_session(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO turns (session_id, turn_index, speaker_kind, created_at)"
            " VALUES (?, 0, 'player', 't')",
            (sid,),
        )


def test_gm_turn_cannot_carry_a_recording(db) -> None:  # type: ignore[no-untyped-def]
    sid = _dialogue_session(db)
    rid = db.execute(
        "INSERT INTO recordings (session_id, wav_path, sample_rate, duration_ms)"
        " VALUES (?, 'a.wav', 16000, 1000)",
        (sid,),
    ).lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO turns (session_id, turn_index, speaker_kind, created_at, recording_id)"
            " VALUES (?, 0, 'gm', 't', ?)",
            (sid, rid),
        )


def test_turn_index_is_unique_within_a_session(db) -> None:  # type: ignore[no-untyped-def]
    sid = _dialogue_session(db)
    insert = (
        "INSERT INTO turns (session_id, turn_index, speaker_kind, created_at)"
        " VALUES (?, 0, 'gm', 't')"
    )
    db.execute(insert, (sid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(insert, (sid,))


def test_get_session_exposes_game_fields(db) -> None:  # type: ignore[no-untyped-def]
    session = get_session(db, _dialogue_session(db))
    assert session is not None
    assert session.mode == "dialogue"
    assert session.game_status == "ongoing"
    assert session.scenario_id is None


def test_list_dialogue_sessions_returns_only_dialogue(db) -> None:  # type: ignore[no-untyped-def]
    from loquor.db import list_dialogue_sessions

    create_session(db, "read_aloud", 250)
    create_session(db, "spontaneous", 250)
    first = _dialogue_session(db)
    second = _dialogue_session(db)
    sessions = list_dialogue_sessions(db)
    assert [s.id for s in sessions] == [first, second]
    assert {s.mode for s in sessions} == {"dialogue"}


def test_open_connection_is_a_plain_second_connection(tmp_path: Path) -> None:
    from loquor.db import open_connection

    path = tmp_path / "loquor.db"
    main = connect(path)
    sid = create_session(main, "spontaneous", 250)

    second = open_connection(path)
    assert second.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert second.execute("PRAGMA busy_timeout").fetchone()[0] >= 1000
    assert get_session(second, sid) is not None  # sees committed rows from the first
    second.close()
    main.close()


def test_open_connection_does_not_create_or_migrate_a_schema(tmp_path: Path) -> None:
    from loquor.db import open_connection

    conn = open_connection(tmp_path / "empty.db")
    tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()
    assert tables[0] == 0
    conn.close()
