"""The turn loop. One spoken turn: ingest -> is there speech? -> transcribe -> game master
-> voices. Everything slower than that is handed to the analysis queue.

State lives in the database; this class only holds the engines. Each failure leaves the
game in a state the next request can continue from:
- game master down: the player's turn is kept, and `advance` asks again without re-recording;
- a voice fails: the line is kept as text, and its audio is synthesised when first requested.
"""

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from loquor import db
from loquor.analysis_queue import AnalysisQueue
from loquor.asr import Transcriber, transcribe_words
from loquor.audio.capture import CaptureVerification
from loquor.game.gm import GameMaster, GMReply, HistoryItem, canonical_json, sanitize_reply
from loquor.game.tts import SpeechSynthesizer, wav_duration_ms
from loquor.game.worker import analyze_turn, words_to_json
from loquor.ingest import ingest_recording
from loquor.modea.align import ReferenceAligner
from loquor.modeb.clause_engines import ClauseAnnotator
from loquor.models import NARRATOR, Character, Language, ScenarioSpec, Session, Turn, VoiceSlot

logger = logging.getLogger(__name__)

MIN_SPEECH_MS = 200  # less detected speech than this is a cough or a click, not a turn
MAX_UPLOAD_BYTES = 16 * 1024 * 1024  # about two minutes of 48 kHz mono PCM


class GameNotFound(Exception):
    pass


class GameConflict(Exception):
    """The request does not fit the state of the game."""


class UploadTooLarge(Exception):
    pass


@dataclass(frozen=True)
class SegmentView:
    id: int
    speaker: str
    name: str | None  # the character's name; None for the narrator


@dataclass(frozen=True)
class GameView:
    """What play is allowed to know. No line text and no transcript: audio only."""

    session_id: int
    result: str  # "reply" | "no_speech"
    game_status: str
    player_turns_used: int
    max_player_turns: int
    turn_index: int | None = None
    scene_status: str | None = None
    segments: tuple[SegmentView, ...] = ()
    verification: CaptureVerification | None = None
    # Milliseconds per stage of this request. Latency is the thing most likely to spoil the
    # game, so every reply says where its time went. Numbers only, never what was said.
    timings_ms: dict[str, int] = field(default_factory=dict)


def scenario_of(session: Session) -> ScenarioSpec:
    """The scenario as it was when the game started, from the session's own snapshot."""
    data = json.loads(session.config_snapshot or "{}")["scenario"]
    characters = tuple(Character(**c) for c in data.pop("characters"))
    return ScenarioSpec(characters=characters, **data)


def _voice_slot(scenario: ScenarioSpec, speaker: str) -> VoiceSlot:
    for character in scenario.characters:
        if character.id == speaker:
            return character.voice_slot
    return NARRATOR


class _Stopwatch:
    def __init__(self) -> None:
        self.laps: dict[str, int] = {}
        self._mark = time.perf_counter()

    def lap(self, name: str) -> None:
        now = time.perf_counter()
        self.laps[name] = round((now - self._mark) * 1000)
        self._mark = now


def _is_story(turn: Turn) -> bool:
    return not (turn.speaker_kind == "player" and turn.outcome == "no_speech")


def _player_turns_used(turns: list[Turn]) -> int:
    return sum(1 for t in turns if t.speaker_kind == "player" and t.outcome == "spoken")


class GameService:
    def __init__(
        self,
        *,
        db_path: Path,
        recordings_dir: Path,
        speech_dir: Path,
        queue: AnalysisQueue,
        speech_queue: AnalysisQueue,
        get_gm: Callable[[], GameMaster],
        get_tts: Callable[[], SpeechSynthesizer],
        get_transcriber: Callable[[], Transcriber],
        get_aligner: Callable[[], ReferenceAligner],
        get_annotator: Callable[[], ClauseAnnotator],
    ) -> None:
        self.db_path = db_path
        self.recordings_dir = recordings_dir
        self.speech_dir = speech_dir
        self.queue = queue
        self.speech_queue = speech_queue
        self._segment_locks: dict[int, threading.Lock] = {}
        self._segment_locks_guard = threading.Lock()
        self.get_gm = get_gm
        self.get_tts = get_tts
        self.get_transcriber = get_transcriber
        self.get_aligner = get_aligner
        self.get_annotator = get_annotator

    # --- starting and ending ---------------------------------------------------------------

    def start(
        self, conn: sqlite3.Connection, scenario_id: int, pause_threshold_ms: int
    ) -> GameView:
        scenario = db.get_scenario(conn, scenario_id)
        if scenario is None:
            raise GameNotFound("scenario not found")
        gm, tts = self.get_gm(), self.get_tts()
        self._warm_up(scenario.language)
        watch = _Stopwatch()
        # Ask for the opening before anything is stored: no game master, no half-made game.
        opening = sanitize_reply(
            gm.reply(scenario.spec, [], 0, scenario.spec.max_player_turns), scenario.spec
        )
        watch.lap("game_master")
        snapshot = {
            "scenario": asdict(scenario.spec),
            "game_master": gm.name,
            "tts_engine": tts.engine,
        }
        session_id = db.create_game_session(
            conn, scenario.id, scenario.language, pause_threshold_ms,
            json.dumps(snapshot, ensure_ascii=False),
        )
        session = db.get_session(conn, session_id)
        assert session is not None
        return self._speak_reply(conn, session, scenario.spec, opening, 0, watch)

    def end(self, conn: sqlite3.Connection, session_id: int) -> str:
        session = self.game(conn, session_id)
        if session.game_status == "ongoing":
            db.set_game_status(conn, session_id, "abandoned")
            return "abandoned"
        assert session.game_status is not None
        return session.game_status

    # --- a turn ----------------------------------------------------------------------------

    def submit_turn(
        self,
        conn: sqlite3.Connection,
        session_id: int,
        audio: bytes,
        capture_settings: dict[str, Any],
        pre_record_gap_ms: int | None,
        replay_count: int,
    ) -> GameView:
        session = self._ongoing_game(conn, session_id)
        if len(audio) > MAX_UPLOAD_BYTES:
            raise UploadTooLarge("recording is too long")
        story = [t for t in db.list_turns(conn, session_id) if _is_story(t)]
        if story and story[-1].speaker_kind == "player":
            raise GameConflict("the last turn is still waiting for the game master: call advance")

        watch = _Stopwatch()
        ingested = ingest_recording(
            conn, self.recordings_dir, session_id, audio, capture_settings
        )
        watch.lap("ingest")
        speech_ms = sum(i.duration_ms for i in ingested.intervals if i.kind == "speech")
        words = (
            transcribe_words(self.get_transcriber(), ingested.wav_path, session.language)
            if speech_ms >= MIN_SPEECH_MS
            else []
        )
        watch.lap("asr")
        if not words:
            # Kept as a turn so its recording is accounted for, but it is not part of the
            # story: the game master never hears about it and the player just tries again.
            db.create_player_turn(
                conn, session_id, ingested.recording_id, "no_speech", None, None, "skipped",
                pre_record_gap_ms, replay_count,
            )
            return replace(
                self._no_speech(conn, session, ingested.verification), timings_ms=watch.laps
            )

        turn_id = db.create_player_turn(
            conn, session_id, ingested.recording_id, "spoken",
            " ".join(w.text for w in words), words_to_json(words), "pending",
            pre_record_gap_ms, replay_count,
        )
        try:
            return replace(
                self.advance(conn, session_id, watch), verification=ingested.verification
            )
        finally:
            # Queued only now, reply or not: the analysis then runs while the player listens,
            # instead of competing with this request's game master call and voices. Measured:
            # a warm turn takes 2.4 s alone and 4.1 s next to a running analysis.
            self.enqueue_analysis(turn_id)

    def advance(
        self, conn: sqlite3.Connection, session_id: int, watch: _Stopwatch | None = None
    ) -> GameView:
        """Make the game master answer the last player turn. Idempotent: if it already has,
        that answer is returned again and nobody is asked anything."""
        session = self.game(conn, session_id)
        scenario = scenario_of(session)
        turns = db.list_turns(conn, session_id)
        story = [t for t in turns if _is_story(t)]
        used = _player_turns_used(turns)
        if story and story[-1].speaker_kind == "gm":
            return self._view(conn, session, scenario, story[-1], used)
        if session.game_status != "ongoing":
            raise GameConflict(f"the game is over ({session.game_status})")

        history = [
            HistoryItem("gm", t.gm_raw_json or "") if t.speaker_kind == "gm"
            else HistoryItem("player", t.text or "")
            for t in story
        ]
        watch = watch or _Stopwatch()
        watch.lap("_before_game_master")
        reply = sanitize_reply(
            self.get_gm().reply(scenario, history, used, scenario.max_player_turns), scenario
        )
        watch.lap("game_master")
        return self._speak_reply(conn, session, scenario, reply, used, watch)

    # --- voices ----------------------------------------------------------------------------

    def segment_audio(self, conn: sqlite3.Connection, segment_id: int) -> Path:
        """The WAV for one spoken line, synthesised now if it has not been yet."""
        segment = db.get_segment(conn, segment_id)
        if segment is None:
            raise GameNotFound("segment not found")
        return self._voiced(conn, segment_id)

    def _voiced(self, conn: sqlite3.Connection, segment_id: int) -> Path:
        """The line's WAV, synthesising it if nobody has yet. The background worker and an
        early request from the browser can want the same line at the same moment; the
        per-line lock makes the second one wait and then find the first one's file."""
        with self._segment_locks_guard:
            lock = self._segment_locks.setdefault(segment_id, threading.Lock())
        with lock:
            segment = db.get_segment(conn, segment_id)
            assert segment is not None
            if segment.audio_path is not None and Path(segment.audio_path).exists():
                return Path(segment.audio_path)
            turn = db.get_turn(conn, segment.turn_id)
            assert turn is not None
            session = db.get_session(conn, turn.session_id)
            assert session is not None
            slot = _voice_slot(scenario_of(session), segment.speaker)
            audio = self.get_tts().synthesize(segment.text, slot, session.language)
            path = self.speech_dir / f"{segment_id}.wav"
            path.write_bytes(audio)
            db.set_segment_audio(conn, segment_id, str(path), wav_duration_ms(audio))
            return path

    def _voice_later(self, segment_ids: list[int]) -> None:
        """On the speech worker, with its own connection: the app's is in autocommit mode
        and shared by the request threads. A failure is logged and left: the line keeps its
        text and is voiced when its audio is requested."""
        conn = db.open_connection(self.db_path)
        try:
            for segment_id in segment_ids:
                try:
                    self._voiced(conn, segment_id)
                except Exception:
                    logger.exception("could not synthesise segment %s", segment_id)
        finally:
            conn.close()

    def _speak_reply(
        self, conn: sqlite3.Connection, session: Session, scenario: ScenarioSpec,
        reply: GMReply, turns_used: int, watch: _Stopwatch,
    ) -> GameView:
        tts = self.get_tts()
        turn_id = db.create_gm_turn(
            conn, session.id, reply.scene_status, canonical_json(reply),
            [(s.speaker, s.text, tts.voice_name(_voice_slot(scenario, s.speaker), session.language))
             for s in reply.segments],
        )
        if reply.scene_status != "ongoing":
            db.set_game_status(conn, session.id, reply.scene_status)
        elif turns_used >= scenario.max_player_turns:
            db.set_game_status(conn, session.id, "turn_cap")
        # Only the first line holds the reply up. The rest are voiced while it plays, so a
        # three-line reply costs the turn one synthesis (about 1 s) instead of three.
        first, *rest = [segment.id for segment in db.list_segments(conn, turn_id)]
        try:
            self._voiced(conn, first)
        except Exception:
            logger.exception("could not synthesise segment %s", first)
        watch.lap("first_voice")
        if rest:
            self.speech_queue.submit(lambda: self._voice_later(rest))
        turn = db.get_turn(conn, turn_id)
        refreshed = db.get_session(conn, session.id)
        assert turn is not None and refreshed is not None
        timings = {name: ms for name, ms in watch.laps.items() if not name.startswith("_")}
        return replace(self._view(conn, refreshed, scenario, turn, turns_used), timings_ms=timings)

    def _warm_up(self, language: Language) -> None:
        """Load the voices, then the ASR model, while the opening is being written. Heavy
        loads take turns (loquor.loading), so the order matters: the voices (about 2 s) are
        needed the moment the opening text arrives, the ASR model (about 10 s) only when the
        player first speaks. Engines without a warm_up are left alone."""

        def warm() -> None:
            for label, get_engine, args in (
                ("voices", self.get_tts, (language,)),
                ("transcriber", self.get_transcriber, ()),
            ):
                try:
                    warm_up = getattr(get_engine(), "warm_up", None)
                    if warm_up is not None:
                        warm_up(*args)
                except Exception:
                    logger.exception("could not warm up the %s", label)

        threading.Thread(target=warm, name="loquor-warmup", daemon=True).start()

    # --- analysis --------------------------------------------------------------------------

    def enqueue_analysis(self, turn_id: int) -> None:
        self.queue.submit(
            lambda: analyze_turn(self.db_path, turn_id, self.get_aligner, self.get_annotator)
        )

    def requeue_unfinished(self, conn: sqlite3.Connection) -> int:
        """At start: turns a previous process left pending or half-done."""
        turns = db.list_turns_by_analysis_status(conn, ("pending", "running"))
        for turn in turns:
            self.enqueue_analysis(turn.id)
        return len(turns)

    def retry_failed(self, conn: sqlite3.Connection, session_id: int) -> int:
        self.game(conn, session_id)
        turns = db.list_turns_by_analysis_status(conn, ("failed",), session_id)
        for turn in turns:
            db.set_turn_analysis(conn, turn.id, "pending")
            self.enqueue_analysis(turn.id)
        return len(turns)

    # --- helpers ---------------------------------------------------------------------------

    def game(self, conn: sqlite3.Connection, session_id: int) -> Session:
        session = db.get_session(conn, session_id)
        if session is None:
            raise GameNotFound("game not found")
        if session.mode != "dialogue":
            raise GameConflict("not a game session")
        return session

    def _ongoing_game(self, conn: sqlite3.Connection, session_id: int) -> Session:
        session = self.game(conn, session_id)
        if session.game_status != "ongoing":
            raise GameConflict(f"the game is over ({session.game_status})")
        return session

    def _no_speech(
        self, conn: sqlite3.Connection, session: Session, verification: CaptureVerification
    ) -> GameView:
        assert session.game_status is not None
        return GameView(
            session_id=session.id, result="no_speech", game_status=session.game_status,
            player_turns_used=_player_turns_used(db.list_turns(conn, session.id)),
            max_player_turns=scenario_of(session).max_player_turns, verification=verification,
        )

    def _view(
        self, conn: sqlite3.Connection, session: Session, scenario: ScenarioSpec, turn: Turn,
        turns_used: int,
    ) -> GameView:
        names = {c.id: c.name for c in scenario.characters}
        assert session.game_status is not None
        return GameView(
            session_id=session.id, result="reply", game_status=session.game_status,
            player_turns_used=turns_used, max_player_turns=scenario.max_player_turns,
            turn_index=turn.turn_index, scene_status=turn.scene_status,
            segments=tuple(
                SegmentView(s.id, s.speaker, names.get(s.speaker))
                for s in db.list_segments(conn, turn.id)
            ),
        )

