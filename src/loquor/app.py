import json
import sqlite3
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from loquor import db
from loquor.audio.capture import verify_capture_settings
from loquor.audio.normalize import normalize_to_analysis_wav
from loquor.audio.syllable_nuclei import detect_syllable_nuclei
from loquor.audio.vad import detect_intervals
from loquor.metrics.acoustic import acoustic_articulation_rate, pause_stats, phonation_time_ratio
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

        intervals = detect_intervals(norm.path)
        nuclei = detect_syllable_nuclei(norm.path)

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
        db.replace_intervals(conn, recording_id, intervals)
        db.replace_nuclei(conn, recording_id, nuclei)
        return {
            "id": recording_id,
            "wav_path": str(norm.path),
            "duration_ms": norm.duration_ms,
            "capture_verification": {"ok": verification.ok, "problems": verification.problems},
        }

    @app.get("/api/recordings/{recording_id}/analysis")
    def recording_analysis(
        recording_id: int, conn: Conn, threshold_ms: int | None = None
    ) -> dict[str, object]:
        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        session = db.get_session(conn, recording.session_id)
        assert session is not None
        if threshold_ms is None:
            threshold_ms = session.pause_threshold_ms

        intervals = db.get_intervals(conn, recording_id)
        nuclei = db.get_nuclei(conn, recording_id)
        stats = pause_stats(intervals, threshold_ms, recording.duration_ms)
        return {
            "syllable_nuclei_count": len(nuclei),
            "articulation_rate_acoustic": acoustic_articulation_rate(len(nuclei), intervals),
            "recording_id": recording_id,
            "mode": session.mode,
            "threshold_ms": threshold_ms,
            "duration_ms": recording.duration_ms,
            "phonation_time_ratio": phonation_time_ratio(intervals, recording.duration_ms),
            "pause_stats": asdict(stats),
            "intervals": [asdict(i) for i in intervals],
        }

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app
