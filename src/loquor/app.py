import json
import sqlite3
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from loquor import db
from loquor.audio.capture import verify_capture_settings
from loquor.audio.normalize import normalize_to_analysis_wav
from loquor.models import Mode

DEFAULT_PAUSE_THRESHOLD_MS = 250

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class SessionCreate(BaseModel):
    mode: Mode
    pause_threshold_ms: int = DEFAULT_PAUSE_THRESHOLD_MS


def _conn(request: Request) -> sqlite3.Connection:
    conn: sqlite3.Connection = request.app.state.db
    return conn


Conn = Annotated[sqlite3.Connection, Depends(_conn)]


def create_app(data_dir: Path) -> FastAPI:
    data_dir = data_dir.resolve()  # stored wav paths must not depend on server cwd
    data_dir.mkdir(parents=True, exist_ok=True)
    recordings_dir = data_dir / "recordings"
    recordings_dir.mkdir(exist_ok=True)

    app = FastAPI(title="loquor")
    app.state.db = db.connect(data_dir / "loquor.db")
    app.state.recordings_dir = recordings_dir

    @app.post("/api/sessions", status_code=201)
    def create_session(body: SessionCreate, conn: Conn) -> dict[str, object]:
        session_id = db.create_session(conn, body.mode, body.pause_threshold_ms)
        return {"id": session_id, "mode": body.mode}

    @app.get("/api/sessions")
    def list_sessions(conn: Conn) -> list[dict[str, object]]:
        return [
            {
                "id": s.id,
                "mode": s.mode,
                "pause_threshold_ms": s.pause_threshold_ms,
                "created_at": s.created_at,
            }
            for s in db.list_sessions(conn)
        ]

    @app.post("/api/sessions/{session_id}/recordings", status_code=201)
    def upload_recording(
        session_id: int,
        conn: Conn,
        audio: Annotated[UploadFile, File()],
        capture_meta: Annotated[str, Form()],
    ) -> dict[str, object]:
        if db.get_session(conn, session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")

        settings = json.loads(capture_meta)
        verification = verify_capture_settings(settings)

        stem = uuid.uuid4().hex
        raw_path = recordings_dir / f"{stem}.raw.wav"
        raw_path.write_bytes(audio.file.read())
        norm = normalize_to_analysis_wav(raw_path, recordings_dir / f"{stem}.wav")

        recording_id = db.create_recording(
            conn,
            session_id=session_id,
            wav_path=str(norm.path),
            sample_rate=norm.sample_rate,
            duration_ms=norm.duration_ms,
            capture_meta=json.dumps(
                {"settings": settings, "verification": verification.__dict__}
            ),
        )
        return {
            "id": recording_id,
            "wav_path": str(norm.path),
            "duration_ms": norm.duration_ms,
            "capture_verification": {"ok": verification.ok, "problems": verification.problems},
        }

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app
