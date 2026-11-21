import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator, model_validator
from starlette.types import Scope

from loquor import db
from loquor.analysis_queue import AnalysisQueue, ThreadAnalysisQueue
from loquor.asr import Transcriber
from loquor.audio.syllable_nuclei import detect_syllable_nuclei
from loquor.game.gm import GameMaster, NoGameMaster
from loquor.game.routes import build_router
from loquor.game.scenarios import seed_scenarios
from loquor.game.service import GameService
from loquor.game.tts import EspeakSynthesizer, SpeechSynthesizer, TTSUnavailable
from loquor.ingest import ingest_recording
from loquor.jurix import db as jurix_db
from loquor.jurix.rehearsal import build_rehearsals as build_jurix_rehearsals
from loquor.jurix.routes import build_router as build_jurix_router
from loquor.jurix.service import JurixService
from loquor.metrics.acoustic import (
    acoustic_articulation_rate,
    pause_stats,
    pauses,
    phonation_time_ratio,
)
from loquor.metrics.fluency import (
    TimedWord,
    mean_length_of_run,
    speech_rate,
    text_articulation_rate,
)
from loquor.metrics.repair import (
    false_start_count,
    filled_pause_indices,
    repetition_count,
    unaligned_phonation,
)
from loquor.modea.align import ReferenceAligner
from loquor.modea.pipeline import analyze_reading, reading_accuracy
from loquor.modeb.clause_engines import ClauseAnnotator
from loquor.modeb.clauses import boundary_gaps, classify_pauses
from loquor.modeb.pipeline import SpokenWord, analyze_speaking
from loquor.models import DrillMode, Interval, Language
from loquor.pronunciation.models import AssessmentResult, PronunciationAssessor
from loquor.rehearsal import db as rehearsal_db
from loquor.rehearsal.feedback import FeedbackProvider, NoFeedback
from loquor.rehearsal.profile import ENGLISH
from loquor.rehearsal.routes import build_router as build_rehearsal_router
from loquor.rehearsal.service import RehearsalService
from loquor.web import Conn


class _RevalidatedStaticFiles(StaticFiles):
    """Static files the browser must revalidate on every load (`Cache-Control: no-cache`).

    The deck and the built frontend change while the app runs; without this header browsers
    keep a heuristically fresh copy (from Last-Modified) and show the old deck or the old
    bundle until a hard reload. Conditional requests still get a cheap 304."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


DEFAULT_PAUSE_THRESHOLD_MS = 250

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class SessionCreate(BaseModel):
    mode: DrillMode  # dialogue sessions are only ever created by the game routes
    language: Language = "en"
    pause_threshold_ms: int = DEFAULT_PAUSE_THRESHOLD_MS
    text_id: int | None = None
    prompt_id: int | None = None

    @model_validator(mode="after")
    def _library_item_matches_mode(self) -> "SessionCreate":
        if self.text_id is not None and self.mode != "read_aloud":
            raise ValueError("text_id is only valid for read_aloud sessions")
        if self.prompt_id is not None and self.mode != "spontaneous":
            raise ValueError("prompt_id is only valid for spontaneous sessions")
        return self


class TextCreate(BaseModel):
    title: str
    body: str
    difficulty: str | None = None
    language: Language = "en"

    @field_validator("title", "body")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be blank")
        return v.strip()


class PronunciationRequest(BaseModel):
    """Optional reviewed transcript; defaults to the stored ASR transcript."""

    transcript: str | None = None


ACOUSTIC_FILLER_MIN_MS = 150


def _repair_metrics(
    words: list["SpokenWord"], intervals: list["Interval"], duration_ms: int
) -> dict[str, object]:
    """Repair metrics with per-metric confidence flags (trap #4: never unqualified)."""
    texts = [w.text for w in words]
    minutes = duration_ms / 60_000
    spans = [
        (w.start_ms, w.end_ms) for w in words if w.start_ms is not None and w.end_ms is not None
    ]
    fillers = filled_pause_indices(texts)
    acoustic = unaligned_phonation(intervals, spans, min_ms=ACOUSTIC_FILLER_MIN_MS)
    return {
        "filled_pauses": {
            "count": len(fillers),
            "per_minute": len(fillers) / minutes if minutes else 0.0,
            "acoustic_candidates": {
                "count": len(acoustic),
                "total_ms": sum(i.duration_ms for i in acoustic),
            },
            # more unaligned phonation than recognised fillers → the ASR likely
            # dropped some; downgrade confidence
            "confidence": "low" if len(acoustic) > len(fillers) else "medium",
            "caveat": "Counted from the verbatim transcript ([UM]/[UH]); cross-checked "
            "against phonation with no aligned word.",
        },
        "repetitions": {
            "count": repetition_count(texts),
            "per_minute": repetition_count(texts) / minutes if minutes else 0.0,
            "confidence": "medium",
            "caveat": "Immediate word/phrase repeats in the verbatim transcript; the ASR "
            "may still silently repair some stutters.",
        },
        "false_starts": {
            "count": false_start_count(texts),
            "per_minute": false_start_count(texts) / minutes if minutes else 0.0,
            "confidence": "low",
            "caveat": "Only cutoff-marked words are counted; constituent-level false "
            "starts need syntactic analysis (M5+).",
        },
    }


def _default_transcriber() -> Transcriber:
    from loquor.asr import CrisperWhisperTranscriber

    return CrisperWhisperTranscriber()


def _default_aligner() -> ReferenceAligner:
    from loquor.modea.align import MMSAligner

    return MMSAligner()


def _default_annotator() -> ClauseAnnotator:
    from loquor.modeb.clause_engines import FullstopSpacyAnnotator

    return FullstopSpacyAnnotator()


def create_app(
    data_dir: Path,
    transcriber: Transcriber | None = None,
    aligner: ReferenceAligner | None = None,
    clause_annotator: ClauseAnnotator | None = None,
    pronunciation_assessor: PronunciationAssessor | None = None,
    french_pronunciation_assessor: PronunciationAssessor | None = None,
    analysis_queue: AnalysisQueue | None = None,
    speech_queue: AnalysisQueue | None = None,
    game_master: GameMaster | None = None,
    synthesizer: SpeechSynthesizer | None = None,
    rehearsal_script: Path | None = None,
    rehearsal_deck: Path | None = None,
    rehearsal_feedback: FeedbackProvider | None = None,
    jurix_dir: Path | None = None,
    jurix_rehearsal_feedback: FeedbackProvider | None = None,
) -> FastAPI:
    data_dir = data_dir.resolve()  # stored wav paths must not depend on server cwd
    data_dir.mkdir(parents=True, exist_ok=True)
    recordings_dir = data_dir / "recordings"
    recordings_dir.mkdir(exist_ok=True)
    speech_dir = data_dir / "speech"  # synthesised game lines, cached per segment
    speech_dir.mkdir(exist_ok=True)
    word_speech_dir = data_dir / "word-speech"  # single-word reference audio, cached

    queue = analysis_queue if analysis_queue is not None else ThreadAnalysisQueue()
    # Its own worker: voicing the rest of a reply must not wait behind turn analysis.
    speech = speech_queue if speech_queue is not None else ThreadAnalysisQueue("loquor-speech")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        speech.shutdown()
        queue.shutdown()  # let queued analysis finish before the database goes away
        app.state.db.close()
        app.state.rehearsal_db.close()
        app.state.jurix_db.close()
        for conn in app.state.jurix_rehearsal_dbs.values():
            conn.close()

    app = FastAPI(title="loquor", lifespan=lifespan)
    app.state.db = db.connect(data_dir / "loquor.db")
    app.state.recordings_dir = recordings_dir
    app.state.analysis_queue = queue
    app.state.rehearsal_db = rehearsal_db.connect(data_dir / "rehearsal.db")
    app.state.jurix_db = jurix_db.connect(data_dir / "jurix.db")
    seed_scenarios(app.state.db)

    def get_transcriber() -> Transcriber:
        nonlocal transcriber
        if transcriber is None:
            transcriber = _default_transcriber()
        return transcriber

    def get_aligner() -> ReferenceAligner:
        nonlocal aligner
        if aligner is None:
            aligner = _default_aligner()
        return aligner

    def get_annotator() -> ClauseAnnotator:
        nonlocal clause_annotator
        if clause_annotator is None:
            clause_annotator = _default_annotator()
        return clause_annotator

    def get_pronunciation_assessor(language: str) -> PronunciationAssessor:
        nonlocal pronunciation_assessor, french_pronunciation_assessor
        if language == "fr":
            if french_pronunciation_assessor is None:
                from loquor.pronunciation.french import FrenchPronunciationAssessor

                french_pronunciation_assessor = FrenchPronunciationAssessor()
            return french_pronunciation_assessor
        if pronunciation_assessor is None:
            from loquor.pronunciation.engine import LocalPronunciationAssessor

            pronunciation_assessor = LocalPronunciationAssessor()
        return pronunciation_assessor

    def get_game_master() -> GameMaster:
        nonlocal game_master
        if game_master is None:
            game_master = NoGameMaster()
        return game_master

    def get_synthesizer() -> SpeechSynthesizer:
        nonlocal synthesizer
        if synthesizer is None:
            synthesizer = EspeakSynthesizer()
        return synthesizer

    game = GameService(
        db_path=data_dir / "loquor.db",
        recordings_dir=recordings_dir,
        speech_dir=speech_dir,
        queue=queue,
        speech_queue=speech,
        get_gm=get_game_master,
        get_tts=get_synthesizer,
        get_transcriber=get_transcriber,
        get_aligner=get_aligner,
        get_annotator=get_annotator,
    )
    game.requeue_unfinished(app.state.db)  # turns a previous process left unanalysed
    app.include_router(build_router(game))

    rehearsal_recordings_dir = data_dir / "rehearsal-recordings"
    rehearsal_recordings_dir.mkdir(exist_ok=True)
    rehearsal = RehearsalService(
        db_path=data_dir / "rehearsal.db",
        recordings_dir=rehearsal_recordings_dir,
        script_path=rehearsal_script,
        get_transcriber=get_transcriber,
        queue=queue,
        feedback=rehearsal_feedback if rehearsal_feedback is not None else NoFeedback(),
    )
    rehearsal.requeue_unfinished(app.state.rehearsal_db)
    app.include_router(build_rehearsal_router(rehearsal))

    jurix = JurixService(jurix_dir)
    app.include_router(
        build_jurix_router(
            jurix,
            data_dir,
            get_assessor=lambda: get_pronunciation_assessor("en"),
            get_tts=get_synthesizer,
        )
    )
    # English run-throughs of the JURIX scripts: their own databases, never rehearsal.db.
    jurix_rehearsal_routers, app.state.jurix_rehearsal_dbs = build_jurix_rehearsals(
        jurix,
        data_dir,
        get_transcriber=get_transcriber,
        queue=queue,
        feedback=(
            jurix_rehearsal_feedback
            if jurix_rehearsal_feedback is not None
            else NoFeedback(ENGLISH)
        ),
    )
    for router in jurix_rehearsal_routers:
        app.include_router(router)

    @app.post("/api/sessions", status_code=201)
    def create_session(body: SessionCreate, conn: Conn) -> dict[str, object]:
        if body.text_id is not None:
            text = db.get_text(conn, body.text_id)
            if text is None:
                raise HTTPException(status_code=404, detail="text not found")
            if text.language != body.language:
                raise HTTPException(status_code=422, detail="text language does not match session")
        if body.prompt_id is not None:
            prompt = db.get_prompt(conn, body.prompt_id)
            if prompt is None:
                raise HTTPException(status_code=404, detail="prompt not found")
            if prompt.language != body.language:
                raise HTTPException(
                    status_code=422, detail="prompt language does not match session"
                )
        session_id = db.create_session(
            conn,
            body.mode,
            body.pause_threshold_ms,
            text_id=body.text_id,
            prompt_id=body.prompt_id,
            language=body.language,
        )
        return {"id": session_id, "mode": body.mode, "language": body.language}

    @app.get("/api/sessions")
    def list_sessions(conn: Conn) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for session in db.list_sessions(conn):
            recording = db.get_latest_recording_for_session(conn, session.id)
            rows.append({
                "id": session.id,
                "mode": session.mode,
                "language": session.language,
                "pause_threshold_ms": session.pause_threshold_ms,
                "created_at": session.created_at,
                "recording_id": recording.id if recording else None,
            })
        return rows

    @app.get("/api/sessions/{session_id}")
    def get_session_detail(session_id: int, conn: Conn) -> dict[str, object]:
        session = db.get_session(conn, session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found")
        recording = db.get_latest_recording_for_session(conn, session_id)
        return {
            "id": session.id,
            "mode": session.mode,
            "language": session.language,
            "pause_threshold_ms": session.pause_threshold_ms,
            "created_at": session.created_at,
            "recording_id": recording.id if recording else None,
            "duration_ms": recording.duration_ms if recording else None,
        }

    @app.post("/api/texts", status_code=201)
    def create_text(body: TextCreate, conn: Conn) -> dict[str, object]:
        text_id = db.create_text(conn, body.title, body.body, body.difficulty, body.language)
        return {"id": text_id}

    @app.get("/api/texts")
    def list_texts(conn: Conn, language: Language | None = None) -> list[dict[str, object]]:
        return [t.__dict__ for t in db.list_texts(conn, language)]

    @app.get("/api/texts/{text_id}")
    def get_text(text_id: int, conn: Conn) -> dict[str, object]:
        text = db.get_text(conn, text_id)
        if text is None:
            raise HTTPException(status_code=404, detail="text not found")
        return text.__dict__

    @app.delete("/api/texts/{text_id}", status_code=204)
    def delete_text(text_id: int, conn: Conn) -> None:
        if not db.delete_text(conn, text_id):
            raise HTTPException(status_code=404, detail="text not found")

    @app.post("/api/prompts", status_code=201)
    def create_prompt(body: TextCreate, conn: Conn) -> dict[str, object]:
        prompt_id = db.create_prompt(conn, body.title, body.body, body.difficulty, body.language)
        return {"id": prompt_id}

    @app.get("/api/prompts")
    def list_prompts(conn: Conn, language: Language | None = None) -> list[dict[str, object]]:
        return [p.__dict__ for p in db.list_prompts(conn, language)]

    @app.delete("/api/prompts/{prompt_id}", status_code=204)
    def delete_prompt(prompt_id: int, conn: Conn) -> None:
        if not db.delete_prompt(conn, prompt_id):
            raise HTTPException(status_code=404, detail="prompt not found")

    @app.post("/api/sessions/{session_id}/recordings", status_code=201)
    def upload_recording(
        session_id: int,
        conn: Conn,
        audio: Annotated[UploadFile, File()],
        capture_meta: Annotated[str, Form()],
    ) -> dict[str, object]:
        existing = db.get_session(conn, session_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="session not found")
        if existing.mode == "dialogue":
            # A game recording only exists as part of a turn; a bare one would be orphaned.
            raise HTTPException(
                status_code=409, detail="dialogue sessions record through the game routes"
            )

        ingested = ingest_recording(
            conn, recordings_dir, session_id, audio.file.read(), json.loads(capture_meta)
        )
        recording_id, wav_path = ingested.recording_id, ingested.wav_path
        verification = ingested.verification
        db.replace_nuclei(conn, recording_id, detect_syllable_nuclei(wav_path))

        session = existing
        if session.mode == "read_aloud" and session.text_id is not None:
            text = db.get_text(conn, session.text_id)
            assert text is not None
            rows = analyze_reading(
                wav_path, text.body, get_transcriber(), get_aligner(), session.language
            )
            db.replace_reading_words(conn, recording_id, rows)
        elif session.mode == "spontaneous":
            spoken = analyze_speaking(
                wav_path, get_transcriber(), get_aligner(), get_annotator(), session.language
            )
            db.replace_transcript_words(conn, recording_id, spoken)

        return {
            "id": recording_id,
            "wav_path": str(wav_path),
            "duration_ms": ingested.duration_ms,
            "capture_verification": {"ok": verification.ok, "problems": verification.problems},
        }

    @app.get("/api/recordings/{recording_id}/audio/clip")
    def recording_clip(recording_id: int, start_ms: int, end_ms: int, conn: Conn) -> Response:
        from loquor.pronunciation.clips import wav_clip

        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        try:
            return Response(wav_clip(Path(recording.wav_path), start_ms, end_ms),
                            media_type="audio/wav")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/recordings/{recording_id}/audio")
    def recording_audio(recording_id: int, conn: Conn) -> FileResponse:
        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        return FileResponse(recording.wav_path, media_type="audio/wav")

    @app.get("/api/recordings/{recording_id}/reading")
    def recording_reading(recording_id: int, conn: Conn) -> dict[str, object]:
        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        session = db.get_session(conn, recording.session_id)
        assert session is not None
        if session.mode != "read_aloud":
            raise HTTPException(
                status_code=409, detail="reading analysis exists only for read_aloud sessions"
            )
        text = db.get_text(conn, session.text_id) if session.text_id is not None else None
        rows = db.get_reading_words(conn, recording_id)
        intervals = db.get_intervals(conn, recording_id)
        nuclei = db.get_nuclei(conn, recording_id)
        stats = pause_stats(intervals, session.pause_threshold_ms, recording.duration_ms)
        return {
            "recording_id": recording_id,
            "reference": {"title": text.title, "body": text.body} if text else None,
            "words": [asdict(r) for r in rows],
            "summary": {
                "accuracy": reading_accuracy(rows),
                "hesitation_ms": stats.total_ms,
                "articulation_rate_acoustic": acoustic_articulation_rate(len(nuclei), intervals),
            },
        }

    @app.get("/api/recordings/{recording_id}/speaking")
    def recording_speaking(recording_id: int, conn: Conn) -> dict[str, object]:
        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        session = db.get_session(conn, recording.session_id)
        assert session is not None
        if session.mode != "spontaneous":
            raise HTTPException(
                status_code=409,
                detail="utterance-fluency analysis exists only for spontaneous sessions",
            )
        prompt = (
            db.get_prompt(conn, session.prompt_id) if session.prompt_id is not None else None
        )
        words = db.get_transcript_words(conn, recording_id)
        intervals = db.get_intervals(conn, recording_id)
        nuclei = db.get_nuclei(conn, recording_id)
        threshold = session.pause_threshold_ms
        stats = pause_stats(intervals, threshold, recording.duration_ms)
        pause_list = pauses(intervals, threshold)
        timed = [TimedWord(w.text, w.start_ms, w.end_ms, w.syllables) for w in words]
        total_syllables = sum(w.syllables for w in words)
        rule_words = sum(1 for w in words if w.syllable_method == "rule")
        boundaries = boundary_gaps(
            [w.punct_label for w in words],
            [w.position for w in words if w.is_clause_start],
        )
        locations = classify_pauses(
            pause_list, [(w.start_ms, w.end_ms) for w in words], boundaries
        )
        minutes = recording.duration_ms / 60_000
        mid = [loc for loc in locations if loc.location == "mid_clause"]
        end = [loc for loc in locations if loc.location == "end_clause"]
        return {
            "recording_id": recording_id,
            "prompt": {"title": prompt.title, "body": prompt.body} if prompt else None,
            "pause_locations": [
                {
                    "start_ms": loc.pause.start_ms,
                    "end_ms": loc.pause.end_ms,
                    "location": loc.location,
                    "gap": loc.gap,
                }
                for loc in locations
            ],
            "breakdown": {
                "mid_clause_pause_count": len(mid),
                "end_clause_pause_count": len(end),
                "mid_clause_pause_rate_per_min": len(mid) / minutes if minutes else 0.0,
                "end_clause_pause_rate_per_min": len(end) / minutes if minutes else 0.0,
                "caveat": "Clause boundaries are heuristic: restored punctuation "
                "(parliamentary-speech model) plus a dependency parse over the "
                "disfluent transcript. Edge pauses are excluded from both rates.",
            },
            "transcript": " ".join(w.text for w in words),
            "words": [asdict(w) for w in words],
            "metrics": {
                "speech_rate": speech_rate(total_syllables, recording.duration_ms),
                "articulation_rate_text": text_articulation_rate(total_syllables, intervals),
                "articulation_rate_acoustic": acoustic_articulation_rate(len(nuclei), intervals),
                "phonation_time_ratio": phonation_time_ratio(intervals, recording.duration_ms),
                "mean_length_of_run": mean_length_of_run(timed, pause_list),
            },
            "repair": _repair_metrics(words, intervals, recording.duration_ms),
            "syllable_fallback_rate": rule_words / len(words) if words else 0.0,
            "pause_stats": asdict(stats),
            "intervals": [asdict(i) for i in intervals],
            "threshold_ms": threshold,
            "duration_ms": recording.duration_ms,
        }

    @app.get("/api/pronunciation/reference")
    def word_reference(word: str, language: Language = "en") -> Response:
        from loquor.pronunciation.playback import reference_audio

        try:
            audio = reference_audio(get_synthesizer(), word, language, word_speech_dir)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (TTSUnavailable, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(audio, media_type="audio/wav")

    @app.post("/api/recordings/{recording_id}/pronunciation")
    def recording_pronunciation(
        recording_id: int,
        conn: Conn,
        body: PronunciationRequest | None = None,
    ) -> dict[str, object]:
        """Assess word/phoneme pronunciation for a spontaneous or game-turn recording.

        This is deliberately explicit and separate from fluency analysis: the local
        scorer is experimental and can take considerably longer on first use.
        """
        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        session = db.get_session(conn, recording.session_id)
        assert session is not None
        if session.mode not in ("spontaneous", "dialogue"):
            raise HTTPException(
                status_code=409,
                detail="pronunciation assessment supports spontaneous and dialogue sessions",
            )
        if session.mode == "dialogue":
            # Chunking uses the stored word timings, which the deferred analysis writes.
            turn = db.get_turn_for_recording(conn, recording_id)
            if turn is None or turn.analysis_status != "done":
                raise HTTPException(
                    status_code=409, detail="this turn is still being analysed; try again shortly"
                )
        words = db.get_transcript_words(conn, recording_id)
        transcript = body.transcript.strip() if body and body.transcript else " ".join(
            w.text for w in words
        )
        if not transcript:
            raise HTTPException(status_code=422, detail="a transcript is required")
        from loquor.pronunciation.models import ModelsUnavailable
        from loquor.pronunciation.segmented import AssessmentError, assess_recording

        try:
            result = assess_recording(get_pronunciation_assessor(session.language),
                                      Path(recording.wav_path), transcript, words, session.language)
        except AssessmentError as exc:
            raise HTTPException(status_code=422,
                                detail={"code": exc.code, "message": str(exc)}) from exc
        except ModelsUnavailable as exc:
            raise HTTPException(status_code=503, detail={"code": "models_unavailable",
                                                       "message": str(exc)}) from exc
        except (ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(status_code=422, detail={"code": "processing_failed",
                                                       "message": str(exc)}) from exc
        from loquor.pronunciation.clips import attach_playback, wav_duration_ms

        attach_playback(result, words, wav_duration_ms(Path(recording.wav_path)))
        payload = result.model_dump()
        db.save_pronunciation_assessment(conn, recording_id, payload)
        return payload

    @app.get("/api/recordings/{recording_id}/pronunciation")
    def get_recording_pronunciation(recording_id: int, conn: Conn) -> dict[str, object]:
        recording = db.get_recording(conn, recording_id)
        if recording is None:
            raise HTTPException(status_code=404, detail="recording not found")
        result = db.get_latest_pronunciation_assessment(conn, recording_id)
        if result is None:
            raise HTTPException(status_code=404, detail="pronunciation assessment not found")
        from loquor.pronunciation.clips import attach_playback, wav_duration_ms

        assessment = AssessmentResult.model_validate(result)
        attach_playback(assessment, db.get_transcript_words(conn, recording_id),
                        wav_duration_ms(Path(recording.wav_path)))
        return assessment.model_dump()

    @app.get("/api/trends/{mode}")
    def trends(
        mode: DrillMode, conn: Conn, threshold_ms: int | None = None
    ) -> dict[str, object]:
        """Per-metric time series for ONE drill mode. There is no combined view, ever.

        Dialogue has its own endpoint: its points are pooled per game session, not per
        recording, so it cannot be a third value of this parameter."""
        series: dict[str, list[dict[str, object]]] = {}

        def add(name: str, rec_id: int, created: str, value: float | None) -> None:
            if value is not None:
                series.setdefault(name, []).append(
                    {"recording_id": rec_id, "created_at": created, "value": value}
                )

        for recording, session in db.list_recordings_by_mode(conn, mode):
            threshold = threshold_ms if threshold_ms is not None else session.pause_threshold_ms
            intervals = db.get_intervals(conn, recording.id)
            nuclei = db.get_nuclei(conn, recording.id)
            stats = pause_stats(intervals, threshold, recording.duration_ms)
            rid, created = recording.id, session.created_at
            minutes = recording.duration_ms / 60_000

            add("phonation_time_ratio", rid, created,
                phonation_time_ratio(intervals, recording.duration_ms))
            add("articulation_rate_acoustic", rid, created,
                acoustic_articulation_rate(len(nuclei), intervals))
            add("pause_count", rid, created, stats.count)
            add("mean_pause_ms", rid, created, stats.mean_ms)

            if mode == "read_aloud":
                rows = db.get_reading_words(conn, recording.id)
                if rows:
                    add("accuracy", rid, created, reading_accuracy(rows))
                add("hesitation_ms", rid, created, stats.total_ms)
            elif mode == "spontaneous":
                words = db.get_transcript_words(conn, recording.id)
                if not words:
                    continue
                texts = [w.text for w in words]
                total_syllables = sum(w.syllables for w in words)
                timed = [TimedWord(w.text, w.start_ms, w.end_ms, w.syllables) for w in words]
                pause_list = pauses(intervals, threshold)
                boundaries = boundary_gaps(
                    [w.punct_label for w in words],
                    [w.position for w in words if w.is_clause_start],
                )
                locations = classify_pauses(
                    pause_list, [(w.start_ms, w.end_ms) for w in words], boundaries
                )
                add("speech_rate", rid, created,
                    speech_rate(total_syllables, recording.duration_ms))
                add("articulation_rate_text", rid, created,
                    text_articulation_rate(total_syllables, intervals))
                add("mean_length_of_run", rid, created, mean_length_of_run(timed, pause_list))
                add("mid_clause_pause_rate_per_min", rid, created,
                    sum(1 for x in locations if x.location == "mid_clause") / minutes)
                add("end_clause_pause_rate_per_min", rid, created,
                    sum(1 for x in locations if x.location == "end_clause") / minutes)
                add("filled_pauses_per_min", rid, created,
                    len(filled_pause_indices(texts)) / minutes)
                add("repetitions_per_min", rid, created, repetition_count(texts) / minutes)
                add("false_starts_per_min", rid, created, false_start_count(texts) / minutes)

        return {"mode": mode, "threshold_ms": threshold_ms, "series": series}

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

    if rehearsal_deck is not None:
        app.mount(
            "/rehearsal-deck",
            _RevalidatedStaticFiles(directory=str(rehearsal_deck), html=True),
            name="rehearsal-deck",
        )

    if FRONTEND_DIST.is_dir():
        app.mount(
            "/", _RevalidatedStaticFiles(directory=FRONTEND_DIST, html=True), name="frontend"
        )

    return app
