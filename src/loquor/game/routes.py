"""HTTP for the game. Responses during play carry audio URLs and state, never line text or
the player's transcript: the screen is for listening."""

import json
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from loquor import db
from loquor.game.gm import GMFailed, GMUnavailable
from loquor.game.report import build_report, dialogue_trends
from loquor.game.scenarios import ScenarioCreate
from loquor.game.service import (
    GameConflict,
    GameNotFound,
    GameService,
    GameView,
    UploadTooLarge,
)
from loquor.game.tts import TTSUnavailable
from loquor.models import Language, Scenario
from loquor.web import Conn

DEFAULT_PAUSE_THRESHOLD_MS = 250


class GameStart(BaseModel):
    scenario_id: int
    pause_threshold_ms: int = DEFAULT_PAUSE_THRESHOLD_MS


class TurnMeta(BaseModel):
    """Measured by the browser clock; the acoustic half of response latency is ours."""

    pre_record_gap_ms: int | None = Field(default=None, ge=0)
    replay_count: int = Field(default=0, ge=0)


def _scenario_json(scenario: Scenario) -> dict[str, object]:
    return {
        "id": scenario.id,
        **asdict(scenario.spec),
        "is_seed": scenario.seed_key is not None,
        "created_at": scenario.created_at,
    }


def _view_json(view: GameView) -> dict[str, object]:
    body: dict[str, object] = {
        "session_id": view.session_id,
        "result": view.result,
        "game_status": view.game_status,
        "player_turns_used": view.player_turns_used,
        "max_player_turns": view.max_player_turns,
    }
    if view.turn_index is not None:
        body["turn"] = {
            "turn_index": view.turn_index,
            "scene_status": view.scene_status,
            "segments": [
                {"id": s.id, "speaker": s.speaker, "name": s.name,
                 "audio_url": f"/api/game/segments/{s.id}/audio"}
                for s in view.segments
            ],
        }
    if view.timings_ms:
        body["timings_ms"] = view.timings_ms
    if view.verification is not None:
        body["capture_verification"] = {
            "ok": view.verification.ok, "problems": view.verification.problems,
        }
    return body


def _error(status: int, code: str, message: str, retryable: bool) -> HTTPException:
    return HTTPException(
        status_code=status, detail={"code": code, "message": message, "retryable": retryable}
    )


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, GameNotFound):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, GameConflict):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, UploadTooLarge):
        return HTTPException(status_code=413, detail=str(error))
    if isinstance(error, GMUnavailable):
        return _error(503, "gm_unavailable", str(error), retryable=True)
    if isinstance(error, GMFailed):
        return _error(502, "gm_failed", str(error), retryable=True)
    if isinstance(error, TTSUnavailable):
        return _error(503, "tts_unavailable", str(error), retryable=False)
    raise error


_HANDLED = (GameNotFound, GameConflict, UploadTooLarge, GMUnavailable, GMFailed, TTSUnavailable)


def build_router(service: GameService) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/game/status")
    def status() -> dict[str, object]:
        gm, tts = service.get_gm(), service.get_tts()
        gm_reason, tts_reason = gm.unavailable_reason(), tts.unavailable_reason()
        return {
            "gm": {"available": gm_reason is None, "reason": gm_reason, "name": gm.name},
            "tts": {"available": tts_reason is None, "reason": tts_reason, "engine": tts.engine},
        }

    @router.get("/scenarios")
    def list_scenarios(conn: Conn, language: Language | None = None) -> list[dict[str, object]]:
        return [_scenario_json(s) for s in db.list_scenarios(conn, language)]

    @router.post("/scenarios", status_code=201)
    def create_scenario(body: ScenarioCreate, conn: Conn) -> dict[str, object]:
        return {"id": db.create_scenario(conn, body.to_spec())}

    @router.delete("/scenarios/{scenario_id}", status_code=204)
    def delete_scenario(scenario_id: int, conn: Conn) -> None:
        outcome = db.delete_scenario(conn, scenario_id)
        if outcome == "missing":
            raise HTTPException(status_code=404, detail="scenario not found")
        if outcome == "seed":
            raise HTTPException(status_code=409, detail="built-in scenarios cannot be deleted")

    @router.post("/game", status_code=201)
    def start_game(body: GameStart, conn: Conn) -> dict[str, object]:
        try:
            return _view_json(service.start(conn, body.scenario_id, body.pause_threshold_ms))
        except _HANDLED as error:
            raise _translate(error) from error

    @router.post("/game/{session_id}/turns")
    def submit_turn(
        session_id: int,
        conn: Conn,
        audio: Annotated[UploadFile, File()],
        capture_meta: Annotated[str, Form()],
        turn_meta: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        meta = TurnMeta.model_validate_json(turn_meta) if turn_meta else TurnMeta()
        settings: dict[str, Any] = json.loads(capture_meta)
        try:
            view = service.submit_turn(
                conn, session_id, audio.file.read(), settings,
                meta.pre_record_gap_ms, meta.replay_count,
            )
        except _HANDLED as error:
            raise _translate(error) from error
        return _view_json(view)

    @router.post("/game/{session_id}/advance")
    def advance(session_id: int, conn: Conn) -> dict[str, object]:
        try:
            return _view_json(service.advance(conn, session_id))
        except _HANDLED as error:
            raise _translate(error) from error

    @router.post("/game/{session_id}/end")
    def end_game(session_id: int, conn: Conn) -> dict[str, object]:
        try:
            return {"session_id": session_id, "game_status": service.end(conn, session_id)}
        except _HANDLED as error:
            raise _translate(error) from error

    @router.post("/game/{session_id}/analysis/retry")
    def retry_analysis(session_id: int, conn: Conn) -> dict[str, object]:
        try:
            return {"requeued": service.retry_failed(conn, session_id)}
        except _HANDLED as error:
            raise _translate(error) from error

    @router.get("/game/trends")
    def trends(conn: Conn, threshold_ms: int | None = None) -> dict[str, object]:
        return dialogue_trends(conn, threshold_ms)

    @router.get("/game/{session_id}/report")
    def report(session_id: int, conn: Conn, threshold_ms: int | None = None) -> dict[str, object]:
        try:
            return build_report(conn, service.game(conn, session_id), threshold_ms)
        except _HANDLED as error:
            raise _translate(error) from error

    @router.get("/game/segments/{segment_id}/audio")
    def segment_audio(segment_id: int, conn: Conn) -> FileResponse:
        try:
            path = service.segment_audio(conn, segment_id)
        except _HANDLED as error:
            raise _translate(error) from error
        except RuntimeError as error:
            raise _error(503, "tts_failed", str(error), retryable=True) from error
        return FileResponse(path, media_type="audio/wav")

    return router
