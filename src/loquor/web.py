"""FastAPI plumbing shared by the route modules."""

import sqlite3
from typing import Annotated

from fastapi import Depends, Request


def _conn(request: Request) -> sqlite3.Connection:
    conn: sqlite3.Connection = request.app.state.db
    return conn


Conn = Annotated[sqlite3.Connection, Depends(_conn)]
