"""Timed English run-throughs of the JURIX scripts: one `RehearsalService` per script in
`REHEARSAL_SLUGS`, at `/api/jurix/rehearsal/<slug>`, with the same sub-routes as the Portuguese
rehearsal. Each has its own database (`<data_dir>/jurix-rehearsal-<slug>.db`) and recordings
directory (`<data_dir>/jurix-rehearsal-<slug>-recordings`), the English profile and no deck.
Nothing here opens `rehearsal.db`, and no run reaches `sessions`, trends or game reports.

The routes are always mounted; whether a rehearsal is available is checked on every request,
because `GET /api/jurix/content?reload=1` can change the content while the app runs:
- `LOQUOR_JURIX_DIR` unset: 404, and no database or directory is created;
- content with lint errors (a missing or unparseable script is one): 409 for loading the
  script and for starting a session, as the drills refuse attempts until the lint is clean;
  a take in progress and past reports stay reachable.

Like the Portuguese rehearsal, each script is seeded once into its database from the file and
edited there; later changes to the file reach the drills but not the rehearsal (to reseed,
delete the `rehearsal_scripts` row with `PRAGMA foreign_keys=ON`)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from loquor.analysis_queue import AnalysisQueue
from loquor.asr import Transcriber
from loquor.jurix.content import REHEARSAL_SLUGS, SCRIPT_FILES
from loquor.jurix.service import JurixService
from loquor.rehearsal import db as rehearsal_db
from loquor.rehearsal.feedback import FeedbackProvider
from loquor.rehearsal.profile import ENGLISH
from loquor.rehearsal.routes import build_router
from loquor.rehearsal.service import RehearsalService

PREFIX = "/api/jurix/rehearsal"
NOT_CONFIGURED = "JURIX content is not configured (LOQUOR_JURIX_DIR)."
LINT_ERRORS = "The JURIX content has lint errors; fix them first."


def db_path(data_dir: Path, slug: str) -> Path:
    return data_dir / f"jurix-rehearsal-{slug}.db"


def recordings_dir(data_dir: Path, slug: str) -> Path:
    return data_dir / f"jurix-rehearsal-{slug}-recordings"


def unavailable(jurix: JurixService, slug: str) -> HTTPException | None:
    """Why this script's rehearsal cannot be used now, as the error to answer with."""
    if not jurix.configured:
        return HTTPException(status_code=404, detail=NOT_CONFIGURED)
    content = jurix.content
    if content.lint_errors:
        return HTTPException(status_code=409, detail=LINT_ERRORS)
    if slug not in content.scripts:  # the lint reports this; kept so a gap can never 500
        return HTTPException(status_code=404, detail=f"{SCRIPT_FILES[slug]} is missing.")
    return None


def available(jurix: JurixService, slug: str) -> bool:
    return slug in REHEARSAL_SLUGS and unavailable(jurix, slug) is None


def build_rehearsals(
    jurix: JurixService,
    data_dir: Path,
    *,
    get_transcriber: Callable[[], Transcriber],
    queue: AnalysisQueue,
    feedback: FeedbackProvider,
) -> tuple[list[APIRouter], dict[str, sqlite3.Connection]]:
    """(one router per script, the open connections by slug). With JURIX unconfigured there
    are no connections: every route answers 404 before it would need one. The caller closes
    the connections."""
    routers: list[APIRouter] = []
    conns: dict[str, sqlite3.Connection] = {}
    for slug in REHEARSAL_SLUGS:
        script = jurix.directory / SCRIPT_FILES[slug] if jurix.directory is not None else None
        service = RehearsalService(
            db_path=db_path(data_dir, slug),
            recordings_dir=recordings_dir(data_dir, slug),
            script_path=script,
            get_transcriber=get_transcriber,
            queue=queue,
            feedback=feedback,
            profile=ENGLISH,
        )
        if jurix.configured:
            recordings_dir(data_dir, slug).mkdir(exist_ok=True)
            conns[slug] = rehearsal_db.connect(db_path(data_dir, slug))
            service.requeue_unfinished(conns[slug])
        routers.append(
            build_router(
                service,
                f"{PREFIX}/{slug}",
                get_conn=_conn_getter(conns, slug),
                guard=_guard(jurix, slug),
            )
        )
    return routers, conns


def _guard(jurix: JurixService, slug: str) -> Callable[[Request], None]:
    def guard(request: Request) -> None:
        error = unavailable(jurix, slug)
        if error is None:
            return
        if error.status_code == 409 and not _opens_a_take(request, slug):
            return  # a take in progress and past reports survive a lint error
        raise error

    return guard


def _opens_a_take(request: Request, slug: str) -> bool:
    """Loading the script or starting a session: what a lint error refuses."""
    path = request.url.path.removeprefix(f"{PREFIX}/{slug}")
    return (request.method, path) in {("GET", "/script"), ("POST", "/sessions")}


def _conn_getter(
    conns: dict[str, sqlite3.Connection], slug: str
) -> Callable[[Request], sqlite3.Connection]:
    def get_conn(request: Request) -> sqlite3.Connection:
        conn = conns.get(slug)
        if conn is None:
            raise HTTPException(status_code=404, detail=NOT_CONFIGURED)
        return conn

    return get_conn
