"""The rehearsal workflow: start a session, take one audio segment per slide, analyse them
later on the single analysis worker, finish, and ask for discourse feedback.

Writes only to the rehearsal database. Silence detection happens at upload (cheap, needs
the audio); ASR and syllable nuclei are deferred jobs."""

import contextlib
import json
import logging
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from loquor.analysis_queue import AnalysisQueue
from loquor.asr import Transcriber, transcribe_words
from loquor.audio.capture import CaptureVerification, verify_capture_settings
from loquor.audio.normalize import normalize_to_analysis_wav
from loquor.audio.syllable_nuclei import detect_syllable_nuclei
from loquor.audio.vad import detect_intervals
from loquor.db import transaction
from loquor.game.worker import words_to_json
from loquor.rehearsal import db
from loquor.rehearsal.feedback import (
    FeedbackFailed,
    FeedbackProvider,
    FeedbackUnavailable,
    build_feedback_request,
    feedback_to_json,
)
from loquor.rehearsal.profile import PORTUGUESE, RehearsalProfile
from loquor.rehearsal.script import (
    Script,
    ScriptError,
    apply_texts,
    normalize_text,
    only_slide,
    parse_script,
    render_script,
    script_from_json,
    script_to_json,
)

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 64 * 1024 * 1024
MIN_SPEECH_MS = 100
LANGUAGE = PORTUGUESE.language  # the default profile's


class RehearsalNotFound(Exception):
    pass


class RehearsalConflict(Exception):
    pass


class UploadTooLarge(Exception):
    pass


class SegmentDuplicate(RehearsalConflict):
    """This (slide, part) is already stored: a resend after a lost response."""


DUPLICATE_SEGMENT = PORTUGUESE.messages.duplicate_segment


class ScriptUnavailable(Exception):
    """The script path is unset or the file is missing or unparseable. User-facing."""


class InvalidText(Exception):
    """A slide text typed in the app that the script cannot hold. User-facing."""


SAME_TEXT = PORTUGUESE.messages.same_text
TAKE_IN_PROGRESS = PORTUGUESE.messages.take_in_progress
# A full talk is 35 min: a take still "recording" after 3 h is a tab that died.
TAKE_WINDOW = timedelta(hours=3)


@dataclass(frozen=True)
class EditReceipt:
    edit_id: int
    slide_n: int
    text: str
    word_count: int


def session_final_script(session: db.RehearsalSession, edits: list[db.SlideEdit]) -> Script:
    """The session's snapshot with its own edits applied in id order: the last one of a
    slide wins. A later take's edits never reach an older session."""
    ordered = sorted(edits, key=lambda e: e.id)
    return apply_texts(
        script_from_json(session.script_json), {e.slide_n: e.after_text for e in ordered}
    )


def session_scope_script(session: db.RehearsalSession, edits: list[db.SlideEdit]) -> Script:
    """What the take is measured against: the final script, cut down to the one slide when
    the take is a single-slide one."""
    script = session_final_script(session, edits)
    return script if session.slide_n is None else only_slide(script, session.slide_n)


@dataclass(frozen=True)
class SegmentReceipt:
    segment_id: int
    slide_n: int
    part: int
    duration_ms: int
    verification: CaptureVerification


class RehearsalService:
    def __init__(
        self,
        *,
        db_path: Path,
        recordings_dir: Path,
        script_path: Path | None,
        get_transcriber: Callable[[], Transcriber],
        queue: AnalysisQueue,
        feedback: FeedbackProvider,
        profile: RehearsalProfile = PORTUGUESE,
    ) -> None:
        """`feedback` speaks for itself: give it the same profile (`feedback_from_env`)."""
        self.profile = profile
        self.messages = profile.messages
        self.db_path = db_path
        self.recordings_dir = recordings_dir
        # Path identity is the resolved path: a moved or renamed file is a new working copy.
        self.script_path = script_path.resolve() if script_path is not None else None
        self.get_transcriber = get_transcriber
        self.queue = queue
        self.feedback = feedback

    def _working_script(self, conn: sqlite3.Connection) -> db.WorkingScript:
        """The stored working copy of the configured script, seeded from the file the first
        time. Once seeded the file is never opened again."""
        if self.script_path is None:
            raise ScriptUnavailable(self.messages.no_script)
        source = str(self.script_path)
        working = db.get_working_script(conn, source)
        if working is not None:
            return working
        try:
            markdown = self.script_path.read_text(encoding="utf-8")
            parse_script(markdown)
        except OSError as error:
            raise ScriptUnavailable(self.messages.unreadable_script.format(error=error)) from error
        except (ScriptError, UnicodeDecodeError) as error:
            raise ScriptUnavailable(self.messages.invalid_script.format(error=error)) from error
        # A concurrent request may have seeded it first: theirs is the same file.
        with contextlib.suppress(sqlite3.IntegrityError):
            db.create_working_script(conn, source, markdown)
        working = db.get_working_script(conn, source)
        assert working is not None
        return working

    def working_copy(self, conn: sqlite3.Connection) -> tuple[int, Script]:
        """(working copy id, current script): the seed with the latest edit of each slide,
        across every session of this working copy."""
        working = self._working_script(conn)
        try:
            script = apply_texts(parse_script(working.markdown), db.latest_texts(conn, working.id))
        except ScriptError as error:
            raise self._inconsistent(error) from error
        return working.id, script

    def _inconsistent(self, error: ScriptError) -> ScriptUnavailable:
        return ScriptUnavailable(self.messages.inconsistent_script.format(error=error))

    def load_script(self, conn: sqlite3.Connection) -> Script:
        return self.working_copy(conn)[1]

    def download(self, conn: sqlite3.Connection) -> tuple[str, str]:
        """(file name, markdown): the seed file with the current text of each edited slide."""
        working = self._working_script(conn)
        try:
            markdown = render_script(working.markdown, db.latest_texts(conn, working.id))
        except ScriptError as error:
            raise self._inconsistent(error) from error
        return Path(working.source_path).name, markdown

    def start(
        self, conn: sqlite3.Connection, pause_threshold_ms: int, slide_n: int | None = None
    ) -> int:
        """A run of the whole script, or with `slide_n` a take of that slide alone."""
        script_id, script = self.working_copy(conn)
        if slide_n is not None and slide_n not in {s.n for s in script.slides}:
            raise RehearsalConflict(self.messages.slide_outside_script.format(n=slide_n))
        return db.create_session(
            conn,
            pause_threshold_ms=pause_threshold_ms,
            script_json=script_to_json(script),
            script_path=str(self.script_path),
            language=self.profile.language,
            script_id=script_id,
            slide_n=slide_n,
        )

    def edit_slide(
        self,
        conn: sqlite3.Connection,
        session_id: int,
        slide_n: int,
        part: int,
        elapsed_ms: int,
        text: str,
    ) -> EditReceipt:
        """Stores a slide text typed during a pause. It is the session's text for that slide
        from now on, and the working copy's for every later take."""
        session = self._session(conn, session_id)
        if session.status != "recording":
            raise RehearsalConflict(self.messages.not_recording)
        final = session_final_script(session, db.list_edits(conn, session_id))
        slide = next((s for s in final.slides if s.n == slide_n), None)
        if slide is None:
            raise RehearsalConflict(self.messages.slide_outside_script.format(n=slide_n))
        if session.script_id is None:
            raise RehearsalConflict(self.messages.no_living_script)
        return self._record_edit(
            conn,
            script_id=session.script_id,
            session_id=session_id,
            slide_n=slide_n,
            part=part,
            elapsed_ms=elapsed_ms,
            current_text=slide.text,
            text=text,
        )

    def edit_script_slide(self, conn: sqlite3.Connection, slide_n: int, text: str) -> EditReceipt:
        """Stores a slide text typed in the review view, with no take running. It belongs
        to no session: the next take snapshots it, and no report lists it as an edit."""
        since = (datetime.now() - TAKE_WINDOW).isoformat(timespec="seconds")
        if db.any_session_recording(conn, since):
            raise RehearsalConflict(self.messages.take_in_progress)
        script_id, script = self.working_copy(conn)
        slide = next((s for s in script.slides if s.n == slide_n), None)
        if slide is None:
            raise RehearsalNotFound(self.messages.slide_outside_script.format(n=slide_n))
        return self._record_edit(
            conn,
            script_id=script_id,
            session_id=None,
            slide_n=slide_n,
            part=0,
            elapsed_ms=0,
            current_text=slide.text,
            text=text,
        )

    def _record_edit(
        self,
        conn: sqlite3.Connection,
        *,
        script_id: int,
        session_id: int | None,
        slide_n: int,
        part: int,
        elapsed_ms: int,
        current_text: str,
        text: str,
    ) -> EditReceipt:
        """The rules both kinds of edit share: normalise, refuse empty or unchanged text."""
        try:
            text = normalize_text(text)
        except ScriptError as error:
            raise InvalidText(self.messages.invalid_text.format(error=error)) from error
        if not text:
            raise InvalidText(self.messages.empty_text)
        if text == current_text:
            raise RehearsalConflict(self.messages.same_text)
        edit_id = db.insert_edit(
            conn,
            script_id=script_id,
            session_id=session_id,
            slide_n=slide_n,
            part=part,
            elapsed_ms=elapsed_ms,
            before_text=current_text,
            after_text=text,
        )
        return EditReceipt(edit_id, slide_n, text, len(text.split()))

    def _session(self, conn: sqlite3.Connection, session_id: int) -> db.RehearsalSession:
        session = db.get_session(conn, session_id)
        if session is None:
            raise RehearsalNotFound(f"session {session_id}")
        return session

    def submit_segment(
        self,
        conn: sqlite3.Connection,
        session_id: int,
        audio: bytes,
        capture_settings: dict[str, Any],
        slide_n: int,
        part: int,
        client_started_ms: int | None,
        client_ended_ms: int | None,
    ) -> SegmentReceipt:
        """Stores one recorded part. The client numbers the parts, so a retried upload that
        arrives after a later part keeps its place, and a resend of a stored part is refused
        with SegmentDuplicate before anything is written."""
        session = self._session(conn, session_id)
        if session.status != "recording":
            raise RehearsalConflict(self.messages.not_recording)
        if not 1 <= slide_n <= len(script_from_json(session.script_json).slides):
            raise RehearsalConflict(self.messages.slide_outside_script.format(n=slide_n))
        if session.slide_n is not None and slide_n != session.slide_n:
            raise RehearsalConflict(self.messages.slide_outside_script.format(n=slide_n))
        if part < 1:
            raise RehearsalConflict(self.messages.invalid_part.format(part=part))
        if len(audio) > MAX_UPLOAD_BYTES:
            raise UploadTooLarge(self.messages.upload_too_large.format(limit=MAX_UPLOAD_BYTES))
        if db.segment_exists(conn, session_id, slide_n, part):
            raise SegmentDuplicate(self.messages.duplicate_segment)

        verification = verify_capture_settings(capture_settings)
        stem = uuid.uuid4().hex
        raw_path = self.recordings_dir / f"{stem}.raw.wav"
        raw_path.write_bytes(audio)
        norm = normalize_to_analysis_wav(raw_path, self.recordings_dir / f"{stem}.wav")
        intervals = detect_intervals(norm.path)

        try:
            with transaction(conn):
                segment_id = db.create_segment(
                    conn,
                    session_id=session_id,
                    slide_n=slide_n,
                    part=part,
                    client_started_ms=client_started_ms,
                    client_ended_ms=client_ended_ms,
                    raw_wav_path=str(raw_path),
                    wav_path=str(norm.path),
                    sample_rate=norm.sample_rate,
                    duration_ms=norm.duration_ms,
                    capture_meta=json.dumps(
                        {"settings": capture_settings, "verification": verification.__dict__}
                    ),
                )
                db.insert_intervals(conn, segment_id, intervals)
        except sqlite3.IntegrityError as error:
            # A concurrent resend of the same part got in first: keep its row, drop our files.
            raw_path.unlink(missing_ok=True)
            norm.path.unlink(missing_ok=True)
            raise SegmentDuplicate(self.messages.duplicate_segment) from error
        self._enqueue_analysis(segment_id)
        return SegmentReceipt(segment_id, slide_n, part, norm.duration_ms, verification)

    def _enqueue_analysis(self, segment_id: int) -> None:
        self.queue.submit(lambda: self.analyze_segment(segment_id))

    def analyze_segment(self, segment_id: int) -> None:
        """Worker job on its own connection. Never raises: failures are stored."""
        try:
            conn = db.connect(self.db_path)
        except Exception:
            logger.exception("rehearsal analysis could not open the database")
            return
        try:
            segment = db.get_segment(conn, segment_id)
            if segment is None:
                return
            db.set_segment_analysis(conn, segment_id, "running")
            try:
                wav = Path(segment.wav_path)
                intervals = db.get_intervals(conn, segment_id)
                if not intervals:
                    # Never read a missing row set as silence: that would hide real speech.
                    raise ValueError("segment has no intervals")
                speech_ms = sum(i.end_ms - i.start_ms for i in intervals if i.kind == "speech")
                words = (
                    transcribe_words(self.get_transcriber(), wav, self.profile.language)
                    if speech_ms >= MIN_SPEECH_MS
                    else []
                )
                try:
                    nuclei = detect_syllable_nuclei(wav)
                except Exception:
                    logger.exception("syllable nuclei failed for rehearsal segment %s", segment_id)
                    nuclei = []
                db.set_segment_analysis(
                    conn,
                    segment_id,
                    "done",
                    asr_words_json=words_to_json(words),
                    nuclei_json=json.dumps(nuclei),
                )
            except Exception as error:
                db.set_segment_analysis(
                    conn, segment_id, "failed", f"{type(error).__name__}: {error}"
                )
        except Exception:
            logger.exception("rehearsal analysis of segment %s failed", segment_id)
        finally:
            conn.close()

    def reanalyze_segment(self, conn: sqlite3.Connection, session_id: int, segment_id: int) -> None:
        """Queues a failed segment's analysis again. Only a failed one: a pending or running
        segment is already on its way, and a done one has nothing to recover."""
        segment = db.get_segment(conn, segment_id)
        if segment is None or segment.session_id != session_id:
            raise RehearsalNotFound(f"segment {segment_id} in session {session_id}")
        if segment.analysis_status != "failed":
            raise RehearsalConflict(self.messages.reanalyze_not_failed)
        db.set_segment_analysis(conn, segment_id, "pending")
        self._enqueue_analysis(segment_id)

    def segment_audio(self, conn: sqlite3.Connection, session_id: int, segment_id: int) -> Path:
        """The segment's audio as uploaded (not the 16 kHz analysis copy), for playback."""
        segment = db.get_segment(conn, segment_id)
        if segment is None or segment.session_id != session_id:
            raise RehearsalNotFound(f"segment {segment_id} in session {session_id}")
        path = Path(segment.raw_wav_path)
        if not path.is_file():
            raise RehearsalNotFound(
                self.messages.segment_audio_missing.format(segment_id=segment_id)
            )
        return path

    def finish(self, conn: sqlite3.Connection, session_id: int) -> None:
        session = self._session(conn, session_id)
        if session.status != "recording":
            raise RehearsalConflict(self.messages.not_recording)
        if session.slide_n is not None:
            # A single-slide take is repeated quickly: its feedback is asked for on demand.
            db.set_session_status(conn, session_id, "finished")
            return
        # Asked before the transaction: the check may run `claude auth status`.
        check = getattr(self.feedback, "unavailable_reason", None)
        reason: str | None = check() if callable(check) else None
        with transaction(conn):
            db.set_session_status(conn, session_id, "finished")
            if reason is None:
                db.set_feedback(conn, session_id, "pending", model=self.feedback.name)
            else:
                db.set_feedback(
                    conn, session_id, "unavailable", error=reason, model=self.feedback.name
                )
        if reason is None:
            self._enqueue_feedback(session_id)

    def abandon(self, conn: sqlite3.Connection, session_id: int) -> None:
        session = self._session(conn, session_id)
        if session.status != "recording":
            raise RehearsalConflict(self.messages.not_recording)
        db.set_session_status(conn, session_id, "abandoned")

    def retry_feedback(self, conn: sqlite3.Connection, session_id: int) -> None:
        session = self._session(conn, session_id)
        retryable = ["failed", "unavailable"]
        if session.slide_n is not None:
            retryable.append("none")  # a single-slide take: the first request, on demand
        if session.status != "finished" or session.feedback_status not in retryable:
            raise RehearsalConflict(self.messages.feedback_not_retryable)
        self._queue_feedback(conn, session_id)

    def _queue_feedback(self, conn: sqlite3.Connection, session_id: int) -> None:
        db.set_feedback(conn, session_id, "pending", model=self.feedback.name)
        self._enqueue_feedback(session_id)

    def _enqueue_feedback(self, session_id: int) -> None:
        self.queue.submit(lambda: self.request_feedback(session_id))

    def request_feedback(self, session_id: int) -> None:
        """Worker job on its own connection. Never raises: the outcome is stored."""
        try:
            conn = db.connect(self.db_path)
        except Exception:
            logger.exception("rehearsal feedback could not open the database")
            return
        try:
            session = db.get_session(conn, session_id)
            if session is None or session.status != "finished":
                return
            model = self.feedback.name
            try:
                edits = db.list_edits(conn, session_id)
                request = build_feedback_request(
                    session_scope_script(session, edits),
                    db.list_segments(conn, session_id),
                    {e.slide_n for e in edits},
                )
                result = self.feedback.assess(request)
            except FeedbackUnavailable as error:
                db.set_feedback(conn, session_id, "unavailable", error=str(error), model=model)
            except FeedbackFailed as error:
                db.set_feedback(conn, session_id, "failed", error=str(error), model=model)
            except Exception as error:
                db.set_feedback(
                    conn,
                    session_id,
                    "failed",
                    error=f"{type(error).__name__}: {error}",
                    model=model,
                )
            else:
                db.set_feedback(
                    conn, session_id, "done", feedback_json=feedback_to_json(result), model=model
                )
        except Exception:
            logger.exception("rehearsal feedback for session %s failed", session_id)
        finally:
            conn.close()

    def requeue_unfinished(self, conn: sqlite3.Connection) -> int:
        ids = db.unfinished_segment_ids(conn)
        for segment_id in ids:
            self._enqueue_analysis(segment_id)
        sessions = db.sessions_with_pending_feedback(conn)
        for session_id in sessions:
            self._enqueue_feedback(session_id)
        return len(ids) + len(sessions)
