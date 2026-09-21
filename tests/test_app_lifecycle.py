"""The app owns the analysis queue and the database connection, and releases both."""

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.analysis_queue import ThreadAnalysisQueue
from loquor.app import create_app


class SpyQueue:
    def __init__(self) -> None:
        self.shut_down = False

    def submit(self, job) -> None:  # type: ignore[no-untyped-def]
        job()

    def shutdown(self) -> None:
        self.shut_down = True


def test_shutdown_stops_the_queue_and_closes_the_database(tmp_path: Path) -> None:
    queue = SpyQueue()
    app = create_app(tmp_path, analysis_queue=queue)
    with TestClient(app) as client:
        assert client.get("/api/sessions").status_code == 200
        assert not queue.shut_down
    assert queue.shut_down
    with pytest.raises(sqlite3.ProgrammingError):
        app.state.db.execute("SELECT 1")


def test_default_queue_is_the_single_worker_thread_queue(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    with TestClient(app):
        assert isinstance(app.state.analysis_queue, ThreadAnalysisQueue)
