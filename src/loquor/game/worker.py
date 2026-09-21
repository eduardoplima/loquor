"""Deferred analysis of one player turn: everything the story did not need.

The turn request transcribed the recording and moved on. This attaches forced-alignment
timings, syllables, clause evidence and syllable nuclei, and writes the same raw rows a
Mode B recording gets, so dialogue metrics are computed from them exactly like any other.
"""

import json
from collections.abc import Callable
from pathlib import Path

from loquor import db
from loquor.asr import TranscriptWord
from loquor.audio.syllable_nuclei import detect_syllable_nuclei
from loquor.modea.align import ReferenceAligner
from loquor.modeb.clause_engines import ClauseAnnotator
from loquor.modeb.pipeline import annotate_transcript


def words_to_json(words: list[TranscriptWord]) -> str:
    return json.dumps([[w.text, w.start_ms, w.end_ms] for w in words], ensure_ascii=False)


def words_from_json(text: str) -> list[TranscriptWord]:
    return [TranscriptWord(t, s, e) for t, s, e in json.loads(text)]


def analyze_turn(
    db_path: Path,
    turn_id: int,
    get_aligner: Callable[[], ReferenceAligner],
    get_annotator: Callable[[], ClauseAnnotator],
) -> None:
    """Runs on the analysis worker, on its own connection. Never raises: a failure is
    recorded on the turn, where the report shows it and a retry can find it."""
    conn = db.open_connection(db_path)
    try:
        turn = db.get_turn(conn, turn_id)
        if turn is None or turn.recording_id is None or turn.asr_words_json is None:
            return
        recording = db.get_recording(conn, turn.recording_id)
        if recording is None:
            return
        db.set_turn_analysis(conn, turn_id, "running")
        try:
            wav_path = Path(recording.wav_path)
            nuclei = detect_syllable_nuclei(wav_path)
            words = annotate_transcript(
                wav_path, words_from_json(turn.asr_words_json), get_aligner(), get_annotator()
            )
            db.replace_nuclei(conn, recording.id, nuclei)
            db.replace_transcript_words(conn, recording.id, words)
        except Exception as error:
            db.set_turn_analysis(conn, turn_id, "failed", f"{type(error).__name__}: {error}")
        else:
            db.set_turn_analysis(conn, turn_id, "done")
    finally:
        conn.close()
