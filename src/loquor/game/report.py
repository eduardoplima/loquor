"""After play: the script the screen kept hidden, and how far the analysis has got.

Reads rows and shapes them; it never waits for analysis. Pooled metrics join this in a later
milestone, computed from the same raw rows.
"""

import json
import sqlite3
from collections import Counter

from loquor import db
from loquor.game.service import scenario_of
from loquor.models import Session


def build_report(conn: sqlite3.Connection, session: Session) -> dict[str, object]:
    scenario = scenario_of(session)
    snapshot = json.loads(session.config_snapshot or "{}")
    names = {c.id: c.name for c in scenario.characters}
    turns = db.list_turns(conn, session.id)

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
        else:
            script.append({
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
            })

    counts = Counter(t.analysis_status for t in turns if t.speaker_kind == "player")
    analysis = {
        "done": counts["done"],
        "pending": counts["pending"] + counts["running"],
        "failed": counts["failed"],
        "skipped": counts["skipped"],
    }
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
        "analysis": analysis,
        "partial": analysis["pending"] > 0,
        "script": script,
    }
