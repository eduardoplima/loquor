"""HTTP for the JURIX drills. Reads and writes only the JURIX database and its own files."""

import hashlib
import json
import sqlite3
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

from loquor.audio.capture import verify_capture_settings
from loquor.audio.normalize import normalize_to_analysis_wav
from loquor.game.tts import SpeechSynthesizer, TTSUnavailable
from loquor.jurix import db
from loquor.jurix.assess import assess_item
from loquor.jurix.content import REHEARSAL_SLUGS, DrillItem
from loquor.jurix.service import (
    MAX_CLIP_MS,
    MIN_CLIP_MS,
    JurixService,
    attach_word_playback,
    attempt_score,
    weak_words,
)
from loquor.models import VoiceSlot
from loquor.pronunciation.clips import wav_clip, wav_duration_ms
from loquor.pronunciation.models import AssessmentResult, ModelsUnavailable, PronunciationAssessor

MODEL_VOICE: VoiceSlot = "narrator"


def _jurix_conn(request: Request) -> sqlite3.Connection:
    conn: sqlite3.Connection = request.app.state.jurix_db
    return conn


JurixConn = Annotated[sqlite3.Connection, Depends(_jurix_conn)]


def _error(status: int, code: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, **extra})


def _lint_errors(service: JurixService) -> list[dict[str, Any]]:
    return [
        {"kind": e.kind, "file": e.file, "item": e.item, "tokens": list(e.tokens),
         "message": e.message}
        for e in service.content.lint_errors
    ]


WEAK_WORD_CANDIDATES = 200


def _attempt_body(attempt: db.Attempt) -> dict[str, Any]:
    return {
        "attempt_id": attempt.id,
        "item_id": attempt.item_id,
        "score": attempt.score,
        "duration_ms": attempt.duration_ms,
        "result": json.loads(attempt.result_json),
    }


def build_router(
    service: JurixService,
    data_dir: Path,
    get_assessor: Callable[[], PronunciationAssessor],
    get_tts: Callable[[], SpeechSynthesizer],
) -> APIRouter:
    router = APIRouter(prefix="/api/jurix")
    speech_dir = data_dir / "jurix-speech"
    recordings_dir = data_dir / "jurix-recordings"
    speech_dir.mkdir(exist_ok=True)
    recordings_dir.mkdir(exist_ok=True)

    def item_or_404(item_id: str) -> DrillItem:
        item = service.find_item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="item not found")
        return item

    def attempt_or_404(conn: sqlite3.Connection, attempt_id: int) -> db.Attempt:
        attempt = db.get_attempt(conn, attempt_id)
        if attempt is None:
            raise HTTPException(status_code=404, detail="attempt not found")
        return attempt

    @router.get("/content")
    def content(conn: JurixConn, reload: int = 0) -> dict[str, Any]:
        if reload:
            service.reload()
        loaded = service.content
        if not service.configured:
            return {"configured": False, "lint_errors": [], "scripts": [], "items": []}
        if loaded.lint_errors:
            return {"configured": True, "lint_errors": _lint_errors(service), "items": []}
        summaries = db.item_summaries(conn, [i.id for i in loaded.items])
        items = []
        for item in loaded.items:
            summary = summaries.get(item.id)
            items.append({
                "id": item.id, "kind": item.kind, "source": item.source,
                "block_n": item.block_n, "block_title": item.block_title,
                "category": item.category, "note": item.note,
                "display": item.display, "spoken": item.spoken,
                "attempts": summary.attempts if summary else 0,
                "last_score": summary.last_score if summary else None,
                "best_score": summary.best_score if summary else None,
                "last_attempt_id": summary.last_attempt_id if summary else None,
            })
        scripts = [
            {"slug": slug, "title": script.title,
             "blocks": [{"n": s.n, "title": s.title, "target_s": s.target_s}
                        for s in script.slides],
             # a timed run-through at /api/jurix/rehearsal/<slug> (lint-clean content only)
             "rehearsal": slug in REHEARSAL_SLUGS}
            for slug, script in loaded.scripts.items()
        ]
        return {"configured": True, "lint_errors": [], "scripts": scripts, "items": items}

    @router.get("/items/{item_id}/model")
    def item_model(item_id: str) -> Response:
        item = item_or_404(item_id)
        tts = get_tts()
        reason = tts.unavailable_reason()
        if reason is not None:
            raise _error(503, "tts_unavailable", reason)
        voice = tts.voice_name(MODEL_VOICE, "en")
        # hashed: a fallback engine's name carries its whole unavailability reason
        key = hashlib.sha1(f"{tts.engine}\x00{voice}".encode()).hexdigest()[:12]
        cached = speech_dir / f"{item.id}-{key}.wav"
        if not cached.exists():
            try:
                audio = tts.synthesize(item.spoken, MODEL_VOICE, "en")
            except (TTSUnavailable, RuntimeError) as exc:
                raise _error(503, "tts_unavailable", str(exc)) from exc
            partial = cached.with_name(cached.name + f".{uuid.uuid4().hex}.part")
            partial.write_bytes(audio)
            partial.replace(cached)  # a reader never sees half a file
        return Response(cached.read_bytes(), media_type="audio/wav")

    @router.post("/items/{item_id}/attempts", status_code=201)
    def create_attempt(
        item_id: str,
        conn: JurixConn,
        audio: Annotated[UploadFile, File()],
        capture_meta: Annotated[str, Form()],
    ) -> dict[str, Any]:
        item = item_or_404(item_id)
        if service.content.lint_errors:
            raise _error(409, "lint_errors", "the content has lint errors; fix them first",
                         lint_errors=_lint_errors(service))
        try:
            settings = json.loads(capture_meta)
        except ValueError as exc:
            raise _error(422, "bad_capture_meta", "capture_meta is not valid JSON") from exc
        if not isinstance(settings, dict):
            raise _error(422, "bad_capture_meta", "capture_meta must be a JSON object")
        verification = verify_capture_settings(settings)

        stem = uuid.uuid4().hex
        raw_path = recordings_dir / f"{stem}.raw.wav"
        wav_path = recordings_dir / f"{stem}.wav"

        def discard() -> None:
            raw_path.unlink(missing_ok=True)
            wav_path.unlink(missing_ok=True)

        raw_path.write_bytes(audio.file.read())
        try:
            norm = normalize_to_analysis_wav(raw_path, wav_path)
        except (subprocess.CalledProcessError, OSError) as exc:
            discard()
            raise _error(422, "processing_failed", "The audio could not be decoded.") from exc
        if norm.duration_ms < MIN_CLIP_MS:
            discard()
            raise _error(422, "too_short",
                         "The recording is shorter than 0.25 seconds. Record the whole item.")
        if norm.duration_ms > MAX_CLIP_MS:
            discard()
            raise _error(422, "too_long",
                         "The recording is longer than 30 seconds. Record one item at a time.")

        try:
            result = assess_item(get_assessor(), wav_path, item.spoken, service.content.lexicon)
        except ModelsUnavailable as exc:
            discard()
            raise _error(503, "models_unavailable", str(exc)) from exc
        except (ValueError, RuntimeError, OSError) as exc:
            discard()
            raise _error(422, "processing_failed", str(exc)) from exc
        attach_word_playback(result, wav_duration_ms(wav_path))
        attempt_id = db.insert_attempt(
            conn, item_id=item.id, kind=item.kind, source=item.source, display=item.display,
            spoken=item.spoken, wav_path=str(wav_path), duration_ms=norm.duration_ms,
            model_version=result.model_version, score=attempt_score(result),
            result_json=result.model_dump_json(),
        )
        attempt = attempt_or_404(conn, attempt_id)
        return {**_attempt_body(attempt),
                "capture_verification": {"ok": verification.ok,
                                         "problems": verification.problems}}

    @router.get("/attempts/{attempt_id}")
    def get_attempt(attempt_id: int, conn: JurixConn) -> dict[str, Any]:
        return _attempt_body(attempt_or_404(conn, attempt_id))

    @router.get("/attempts/{attempt_id}/audio")
    def attempt_audio(attempt_id: int, conn: JurixConn) -> FileResponse:
        return FileResponse(attempt_or_404(conn, attempt_id).wav_path, media_type="audio/wav")

    @router.get("/attempts/{attempt_id}/audio/clip")
    def attempt_clip(attempt_id: int, start_ms: int, end_ms: int, conn: JurixConn) -> Response:
        attempt = attempt_or_404(conn, attempt_id)
        try:
            return Response(wav_clip(Path(attempt.wav_path), start_ms, end_ms),
                            media_type="audio/wav")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/weak-words")
    def get_weak_words(conn: JurixConn) -> dict[str, Any]:
        results = [AssessmentResult.model_validate_json(raw) for _, raw in db.result_rows(conn)]
        # more than the panel shows: the client drops function words and one-off words
        words = weak_words(results, service.content.items, limit=WEAK_WORD_CANDIDATES)
        return {"words": [{"word": w.word, "mean_score": w.mean_score, "n": w.n,
                           "item_ids": w.item_ids} for w in words]}

    return router
