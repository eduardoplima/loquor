"""The steps every recording goes through, whichever mode it belongs to: verify the capture
settings, store the raw upload, normalise it, detect speech and silence, persist.

Shared by the drill upload and the game turn so there is one pipeline, not two. It stops
before anything mode-specific or slow: syllable nuclei, ASR and alignment are the caller's.
"""

import json
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loquor import db
from loquor.audio.capture import CaptureVerification, verify_capture_settings
from loquor.audio.normalize import normalize_to_analysis_wav
from loquor.audio.vad import detect_intervals
from loquor.models import Interval


@dataclass(frozen=True)
class IngestedRecording:
    recording_id: int
    wav_path: Path
    duration_ms: int
    intervals: list[Interval]
    verification: CaptureVerification


def ingest_recording(
    conn: sqlite3.Connection,
    recordings_dir: Path,
    session_id: int,
    audio: bytes,
    capture_settings: dict[str, Any],
) -> IngestedRecording:
    verification = verify_capture_settings(capture_settings)

    stem = uuid.uuid4().hex
    raw_path = recordings_dir / f"{stem}.raw.wav"
    raw_path.write_bytes(audio)
    norm = normalize_to_analysis_wav(raw_path, recordings_dir / f"{stem}.wav")

    intervals = detect_intervals(norm.path)

    recording_id = db.create_recording(
        conn,
        session_id=session_id,
        wav_path=str(norm.path),
        sample_rate=norm.sample_rate,
        duration_ms=norm.duration_ms,
        capture_meta=json.dumps(
            {"settings": capture_settings, "verification": verification.__dict__}
        ),
    )
    db.replace_intervals(conn, recording_id, intervals)
    return IngestedRecording(
        recording_id=recording_id,
        wav_path=norm.path,
        duration_ms=norm.duration_ms,
        intervals=intervals,
        verification=verification,
    )
