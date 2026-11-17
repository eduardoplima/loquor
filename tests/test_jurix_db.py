import sqlite3
from pathlib import Path

import pytest

from loquor.jurix import db


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return db.connect(tmp_path / "jurix.db")


def add(conn: sqlite3.Connection, item_id: str, score: float | None, kind: str = "term") -> int:
    return db.insert_attempt(
        conn, item_id=item_id, kind=kind, source="terms", display="D", spoken="s",
        wav_path="/x.wav", duration_ms=900, model_version="m", score=score,
        result_json='{"words": []}',
    )


def test_connect_uses_wal_and_foreign_keys(conn: sqlite3.Connection) -> None:
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_insert_and_get_round_trip(conn: sqlite3.Connection) -> None:
    attempt_id = add(conn, "a1", 71.5)
    attempt = db.get_attempt(conn, attempt_id)
    assert attempt is not None
    assert (attempt.item_id, attempt.score, attempt.duration_ms) == ("a1", 71.5, 900)
    assert attempt.result_json == '{"words": []}'
    assert attempt.created_at
    assert db.get_attempt(conn, 999) is None


def test_kind_is_constrained(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        add(conn, "a1", 50.0, kind="essay")


def test_summaries_count_last_and_best(conn: sqlite3.Connection) -> None:
    add(conn, "a1", 60.0)
    add(conn, "a1", 90.0)
    last = add(conn, "a1", 70.0)
    add(conn, "b2", None)
    add(conn, "c3", 10.0)
    summaries = db.item_summaries(conn, ["a1", "b2", "nope"])
    assert set(summaries) == {"a1", "b2"}
    assert summaries["a1"] == db.ItemSummary("a1", 3, 70.0, 90.0, last)
    assert summaries["b2"].attempts == 1
    assert summaries["b2"].last_score is None and summaries["b2"].best_score is None
    assert db.item_summaries(conn, []) == {}


def test_last_score_is_none_when_newest_attempt_was_unscored(conn: sqlite3.Connection) -> None:
    add(conn, "a1", 80.0)
    add(conn, "a1", None)
    summary = db.item_summaries(conn, ["a1"])["a1"]
    assert summary.last_score is None and summary.best_score == 80.0


def test_result_rows_are_oldest_first(conn: sqlite3.Connection) -> None:
    first, second = add(conn, "a1", 1.0), add(conn, "b2", 2.0)
    assert [i for i, _ in db.result_rows(conn)] == [first, second]
