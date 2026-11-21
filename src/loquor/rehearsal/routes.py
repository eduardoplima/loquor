"""HTTP for the rehearsal. Reads and writes only the rehearsal database it is given."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, ValidationError

from loquor.rehearsal import db
from loquor.rehearsal.report import build_report, report_json, session_summary
from loquor.rehearsal.script import script_from_json
from loquor.rehearsal.service import (
    InvalidText,
    RehearsalConflict,
    RehearsalNotFound,
    RehearsalService,
    ScriptUnavailable,
    UploadTooLarge,
)

DEFAULT_PAUSE_THRESHOLD_MS = 250


def _rehearsal_conn(request: Request) -> sqlite3.Connection:
    conn: sqlite3.Connection = request.app.state.rehearsal_db
    return conn


RehearsalConn = Annotated[sqlite3.Connection, Depends(_rehearsal_conn)]


class SessionStart(BaseModel):
    pause_threshold_ms: int = Field(default=DEFAULT_PAUSE_THRESHOLD_MS, ge=1)
    slide_n: int | None = Field(default=None, ge=1)  # a take of this one slide


class SegmentMeta(BaseModel):
    slide_n: int = Field(ge=1)
    part: int = Field(ge=1)  # numbered by the client, so a late retry keeps its place
    client_started_ms: int | None = Field(default=None, ge=0)
    client_ended_ms: int | None = Field(default=None, ge=0)


class EditBody(BaseModel):
    slide_n: int = Field(ge=1)
    part: int = Field(ge=1)
    elapsed_ms: int = Field(ge=0)
    text: str


class SlideText(BaseModel):
    text: str


def _http(error: Exception) -> HTTPException:
    if isinstance(error, RehearsalConflict):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, InvalidText):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, UploadTooLarge):
        return HTTPException(status_code=413, detail=str(error))
    return HTTPException(status_code=404, detail=str(error))  # not found, script unavailable


_ERRORS = (InvalidText, RehearsalNotFound, RehearsalConflict, UploadTooLarge, ScriptUnavailable)


def content_disposition(filename: str, fallback: str = "roteiro.md") -> str:
    """An attachment header any file name survives: headers are latin-1, so the real name
    goes in RFC 5987 `filename*`, and a plain-ASCII fallback in `filename`."""
    plain = filename.isascii() and filename.isprintable() and not set(filename) & {'"', "\\"}
    fallback = filename if plain else fallback
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"


def build_router(
    service: RehearsalService,
    prefix: str = "/api/rehearsal",
    *,
    get_conn: Callable[[Request], sqlite3.Connection] = _rehearsal_conn,
    guard: Callable[..., None] | None = None,
) -> APIRouter:
    """The rehearsal routes under `prefix`, on the connection `get_conn` returns. `guard`, when
    given, runs before every route (and before `get_conn`) and refuses by raising an
    HTTPException: a rehearsal that is mounted but not available right now."""
    router = APIRouter(
        prefix=prefix, dependencies=[Depends(guard)] if guard is not None else []
    )
    Conn = Annotated[sqlite3.Connection, Depends(get_conn)]  # noqa: N806

    @router.get("/script")
    def get_script(conn: Conn) -> dict[str, Any]:
        try:
            return asdict(service.load_script(conn))
        except ScriptUnavailable as error:
            raise _http(error) from error

    @router.get("/script/download")
    def download_script(conn: Conn) -> PlainTextResponse:
        try:
            filename, markdown = service.download(conn)
        except ScriptUnavailable as error:
            raise _http(error) from error
        return PlainTextResponse(
            markdown,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": content_disposition(
                    filename, service.profile.download_fallback
                )
            },
        )

    @router.post("/sessions/{session_id}/edits", status_code=201)
    def edit_slide(session_id: int, body: EditBody, conn: Conn) -> dict[str, Any]:
        try:
            receipt = service.edit_slide(
                conn, session_id, body.slide_n, body.part, body.elapsed_ms, body.text
            )
        except _ERRORS as error:
            raise _http(error) from error
        return asdict(receipt)

    @router.put("/script/slides/{slide_n}")
    def edit_script_slide(slide_n: int, body: SlideText, conn: Conn) -> dict[str, Any]:
        try:
            receipt = service.edit_script_slide(conn, slide_n, body.text)
        except _ERRORS as error:
            raise _http(error) from error
        return asdict(receipt)

    @router.post("/sessions", status_code=201)
    def start_session(body: SessionStart, conn: Conn) -> dict[str, Any]:
        try:
            session_id = service.start(conn, body.pause_threshold_ms, body.slide_n)
        except _ERRORS as error:
            raise _http(error) from error
        session = db.get_session(conn, session_id)
        assert session is not None
        return {
            "id": session_id,
            "slide_n": session.slide_n,
            "script": asdict(script_from_json(session.script_json)),
        }

    @router.post("/sessions/{session_id}/segments", status_code=201)
    def submit_segment(
        session_id: int,
        conn: Conn,
        audio: Annotated[UploadFile, File()],
        capture_meta: Annotated[str, Form()],
        segment_meta: Annotated[str, Form()],
    ) -> dict[str, Any]:
        try:
            capture = json.loads(capture_meta)
            meta = SegmentMeta.model_validate_json(segment_meta)
        except (json.JSONDecodeError, ValidationError) as error:
            raise HTTPException(status_code=422, detail=f"invalid metadata: {error}") from error
        if not isinstance(capture, dict):
            raise HTTPException(status_code=422, detail="capture_meta must be a JSON object")
        data = audio.file.read()
        try:
            receipt = service.submit_segment(
                conn,
                session_id,
                data,
                capture,
                meta.slide_n,
                meta.part,
                meta.client_started_ms,
                meta.client_ended_ms,
            )
        except _ERRORS as error:
            raise _http(error) from error
        return {
            "segment_id": receipt.segment_id,
            "slide_n": receipt.slide_n,
            "part": receipt.part,
            "duration_ms": receipt.duration_ms,
            "capture_verification": {
                "ok": receipt.verification.ok,
                "problems": receipt.verification.problems,
            },
        }

    @router.post("/sessions/{session_id}/segments/{segment_id}/reanalyze")
    def reanalyze_segment(session_id: int, segment_id: int, conn: Conn) -> dict[str, Any]:
        try:
            service.reanalyze_segment(conn, session_id, segment_id)
        except _ERRORS as error:
            raise _http(error) from error
        return {"segment_id": segment_id, "analysis_status": "pending"}

    @router.get("/sessions/{session_id}/segments/{segment_id}/audio")
    def segment_audio(session_id: int, segment_id: int, conn: Conn) -> FileResponse:
        try:
            path = service.segment_audio(conn, session_id, segment_id)
        except _ERRORS as error:
            raise _http(error) from error
        return FileResponse(path, media_type="audio/wav")

    @router.post("/sessions/{session_id}/finish")
    def finish(session_id: int, conn: Conn) -> dict[str, Any]:
        try:
            service.finish(conn, session_id)
        except _ERRORS as error:
            raise _http(error) from error
        return {"id": session_id, "status": "finished"}

    @router.post("/sessions/{session_id}/abandon")
    def abandon(session_id: int, conn: Conn) -> dict[str, Any]:
        try:
            service.abandon(conn, session_id)
        except _ERRORS as error:
            raise _http(error) from error
        return {"id": session_id, "status": "abandoned"}

    @router.post("/sessions/{session_id}/feedback/retry")
    def retry_feedback(session_id: int, conn: Conn) -> dict[str, Any]:
        try:
            service.retry_feedback(conn, session_id)
        except _ERRORS as error:
            raise _http(error) from error
        return {"id": session_id, "feedback_status": "pending"}

    @router.get("/sessions")
    def list_sessions(conn: Conn) -> list[dict[str, Any]]:
        return [
            session_summary(s, db.list_segments(conn, s.id)) for s in db.list_sessions(conn)
        ]

    @router.get("/sessions/{session_id}/report")
    def get_report(
        session_id: int,
        conn: Conn,
        threshold_ms: Annotated[int | None, Query(ge=1)] = None,
    ) -> dict[str, Any]:
        session = db.get_session(conn, session_id)
        if session is None:
            raise HTTPException(status_code=404, detail=f"session {session_id}")
        report = build_report(
            session,
            db.list_segments(conn, session_id),
            lambda segment_id: db.get_intervals(conn, segment_id),
            threshold_ms if threshold_ms is not None else session.pause_threshold_ms,
            db.list_edits(conn, session_id),
            service.profile,
        )
        return report_json(report)

    return router
