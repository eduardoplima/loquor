"""After play: the script the screen kept hidden, the pooled metrics, and how far the
analysis has got. Reads rows and shapes them; it never waits for analysis.

The same raw rows a Mode B recording gets (intervals, nuclei, transcript words) feed
metrics.dialogue, so a different pause threshold is a read-time filter here too.
"""

import json
import sqlite3
from collections import Counter
from dataclasses import asdict

from loquor import db
from loquor.game.service import scenario_of
from loquor.metrics.acoustic import pauses, trim_edge_silence
from loquor.metrics.dialogue import (
    DialogueMetrics,
    TurnData,
    TurnWord,
    pooled_metrics,
    response_latencies,
)
from loquor.modeb.clauses import boundary_gaps, classify_pauses
from loquor.models import Session, Turn

FRENCH_CAVEAT = (
    "Syllable counts, clause boundaries and filler detection are built for English; "
    "in French the speed and breakdown figures are rough and are left out of trends."
)


def turn_data(conn: sqlite3.Connection, turn: Turn) -> TurnData:
    assert turn.recording_id is not None
    words = db.get_transcript_words(conn, turn.recording_id)
    return TurnData(
        intervals=db.get_intervals(conn, turn.recording_id),
        words=[TurnWord(w.text, w.start_ms, w.end_ms, w.syllables, w.syllable_method)
               for w in words],
        nuclei_count=len(db.get_nuclei(conn, turn.recording_id)),
        pre_record_gap_ms=turn.pre_record_gap_ms,
        replay_count=turn.replay_count,
        boundary_gaps=boundary_gaps(
            [w.punct_label for w in words], [w.position for w in words if w.is_clause_start]
        ),
    )


def session_metrics(
    conn: sqlite3.Connection, session: Session, threshold_ms: int | None = None
) -> tuple[DialogueMetrics, bool]:
    """Pooled metrics over the analysed turns, and whether any turn is still pending."""
    turns = db.list_turns(conn, session.id)
    done = [t for t in turns if t.speaker_kind == "player" and t.analysis_status == "done"]
    pending = any(t.analysis_status in ("pending", "running") for t in turns)
    threshold = threshold_ms if threshold_ms is not None else session.pause_threshold_ms
    return pooled_metrics([turn_data(conn, t) for t in done], threshold), pending


def build_report(
    conn: sqlite3.Connection, session: Session, threshold_ms: int | None = None
) -> dict[str, object]:
    scenario = scenario_of(session)
    snapshot = json.loads(session.config_snapshot or "{}")
    names = {c.id: c.name for c in scenario.characters}
    turns = db.list_turns(conn, session.id)
    threshold = threshold_ms if threshold_ms is not None else session.pause_threshold_ms

    script: list[dict[str, object]] = []
    for turn in turns:
        if turn.speaker_kind == "gm":
            script.append({
                "turn_index": turn.turn_index,
                "kind": "gm",
                "scene_status": turn.scene_status,
                "segments": [
                    {"id": s.id, "speaker": s.speaker, "name": names.get(s.speaker),
                     "text": s.text, "audio_url": f"/api/game/segments/{s.id}/audio"}
                    for s in db.list_segments(conn, turn.id)
                ],
            })
            continue
        line: dict[str, object] = {
            "turn_index": turn.turn_index,
            "kind": "player",
            "outcome": turn.outcome,
            "text": turn.text,
            "recording_id": turn.recording_id,
            "audio_url": f"/api/recordings/{turn.recording_id}/audio",
            "analysis_status": turn.analysis_status,
            "analysis_error": turn.analysis_error,
            "pre_record_gap_ms": turn.pre_record_gap_ms,
            "replay_count": turn.replay_count,
        }
        if turn.analysis_status == "done":
            data = turn_data(conn, turn)
            located = classify_pauses(
                pauses(trim_edge_silence(data.intervals), threshold),
                [(w.start_ms, w.end_ms) for w in data.words], data.boundary_gaps,
            )
            line["duration_ms"] = data.intervals[-1].end_ms if data.intervals else 0
            line["intervals"] = [asdict(i) for i in data.intervals]
            line["pause_locations"] = [
                {"start_ms": x.pause.start_ms, "end_ms": x.pause.end_ms, "location": x.location}
                for x in located
            ]
            line["latency"] = asdict(response_latencies([data])[0])
        script.append(line)

    counts = Counter(t.analysis_status for t in turns if t.speaker_kind == "player")
    analysis = {
        "done": counts["done"],
        "pending": counts["pending"] + counts["running"],
        "failed": counts["failed"],
        "skipped": counts["skipped"],
    }
    metrics, _ = session_metrics(conn, session, threshold)
    return {
        "session_id": session.id,
        "created_at": session.created_at,
        "language": session.language,
        "game_status": session.game_status,
        "scenario": {
            "title": scenario.title, "setting": scenario.setting,
            "player_role": scenario.player_role, "goal": scenario.goal,
            "characters": [{"id": c.id, "name": c.name} for c in scenario.characters],
        },
        "game_master": snapshot.get("game_master"),
        "tts_engine": snapshot.get("tts_engine"),
        "player_turns_used": sum(
            1 for t in turns if t.speaker_kind == "player" and t.outcome == "spoken"
        ),
        "max_player_turns": scenario.max_player_turns,
        "threshold_ms": threshold,
        "analysis": analysis,
        "partial": analysis["pending"] > 0,
        "language_caveat": FRENCH_CAVEAT if session.language == "fr" else None,
        "metrics": asdict(metrics),
        "script": script,
    }


# Metrics that depend on English-only syllable, clause and filler handling.
LANGUAGE_BOUND = {
    "speech_rate", "articulation_rate_text", "mean_length_of_run",
    "mid_clause_pauses_per_minute", "end_clause_pauses_per_minute",
    "filled_pauses_per_minute", "repetitions_per_minute", "false_starts_per_minute",
}


def dialogue_trends(conn: sqlite3.Connection, threshold_ms: int | None = None) -> dict[str, object]:
    """One point per finished, fully analysed game session. Never a recording id: the
    dialogue axis is the session, and it is not the drills' axis."""
    series: dict[str, list[dict[str, object]]] = {}
    for session in db.list_dialogue_sessions(conn):
        if session.game_status == "ongoing":
            continue
        metrics, pending = session_metrics(conn, session, threshold_ms)
        if pending or metrics.turn_count == 0:
            continue
        minutes = metrics.total_window_ms / 60_000
        values: dict[str, float | None] = {
            "response_latency_ms": metrics.latency.median_ms,
            "speech_rate": metrics.speech_rate,
            "articulation_rate_text": metrics.articulation_rate_text,
            "articulation_rate_acoustic": metrics.articulation_rate_acoustic,
            "phonation_time_ratio": metrics.phonation_time_ratio,
            "mean_length_of_run": metrics.mean_length_of_run,
            "pause_count": metrics.pause_count,
            "mean_pause_ms": metrics.mean_pause_ms,
            "mid_clause_pauses_per_minute": metrics.mid_clause_pauses_per_minute,
            "end_clause_pauses_per_minute": metrics.end_clause_pauses_per_minute,
            "filled_pauses_per_minute": metrics.filled_pauses / minutes if minutes else None,
            "repetitions_per_minute": metrics.repetitions / minutes if minutes else None,
            "false_starts_per_minute": metrics.false_starts / minutes if minutes else None,
        }
        for name, value in values.items():
            if value is None or (session.language == "fr" and name in LANGUAGE_BOUND):
                continue
            series.setdefault(name, []).append({
                "session_id": session.id, "created_at": session.created_at,
                "value": value, "low_data": metrics.low_data,
            })
    return {"mode": "dialogue", "threshold_ms": threshold_ms, "series": series}
