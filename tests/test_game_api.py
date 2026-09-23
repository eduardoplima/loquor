"""The turn loop over HTTP, on fakes: no network, no neural models, real ffmpeg and VAD."""

import io
import json
import wave
from pathlib import Path

import pytest
from fakes import (
    FakeAligner,
    FakeAnnotator,
    FakeGameMaster,
    FakePronunciationAssessor,
    FakeSynthesizer,
    FakeTranscriber,
    ManualAnalysisQueue,
)
from fastapi.testclient import TestClient
from httpx2 import Response

from loquor import db
from loquor.analysis_queue import InlineAnalysisQueue
from loquor.app import create_app
from loquor.game.gm import GMFailed, GMReply, GMUnavailable, NoGameMaster, Segment

FIXTURE_WAV = Path(__file__).parent / "fixtures" / "speech_gaps.wav"
GOOD_CAPTURE = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False}


def _silence(seconds: float = 1.0) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


class CountingTranscriber(FakeTranscriber):
    def __init__(self) -> None:
        super().__init__([("i", 100, 200), ("need", 250, 500), ("a", 520, 560),
                          ("stamp", 600, 1000), ("please", 1100, 1500)])
        self.count = 0

    def transcribe(self, wav_path, language="en"):  # type: ignore[no-untyped-def]
        self.count += 1
        return self.words


class Harness:
    def __init__(self, tmp_path: Path, queue=None, replies=None, aligner=None,  # type: ignore[no-untyped-def]
                 speech_queue=None) -> None:
        self.gm = FakeGameMaster(replies)
        self.tts = FakeSynthesizer()
        self.transcriber = CountingTranscriber()
        self.queue = queue if queue is not None else InlineAnalysisQueue()
        self.data_dir = tmp_path
        self.app = create_app(
            tmp_path,
            transcriber=self.transcriber,
            aligner=aligner if aligner is not None else FakeAligner(),
            clause_annotator=FakeAnnotator(),
            analysis_queue=self.queue,
            speech_queue=speech_queue if speech_queue is not None else InlineAnalysisQueue(),
            game_master=self.gm,
            synthesizer=self.tts,
            pronunciation_assessor=FakePronunciationAssessor(),
        )

    @property
    def conn(self):  # type: ignore[no-untyped-def]
        return self.app.state.db


@pytest.fixture
def game(tmp_path: Path):  # type: ignore[no-untyped-def]
    harness = Harness(tmp_path)
    with TestClient(harness.app) as client:
        harness.client = client  # type: ignore[attr-defined]
        yield harness


def _scenario_id(client: TestClient, language: str = "en") -> int:
    return int(client.get(f"/api/scenarios?language={language}").json()[0]["id"])


def _start(client: TestClient, **extra: object) -> dict:  # type: ignore[type-arg]
    resp = client.post("/api/game", json={"scenario_id": _scenario_id(client), **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _speak(client: TestClient, session_id: int, audio: bytes | None = None,
           turn_meta: dict[str, int] | None = None) -> Response:
    data = {"capture_meta": json.dumps(GOOD_CAPTURE)}
    if turn_meta is not None:
        data["turn_meta"] = json.dumps(turn_meta)
    return client.post(
        f"/api/game/{session_id}/turns",
        files={"audio": ("turn.wav", audio or FIXTURE_WAV.read_bytes(), "audio/wav")},
        data=data,
    )


def _contains_text(payload: object, needle: str) -> bool:
    return needle in json.dumps(payload)


# --- status and scenarios -----------------------------------------------------------------


def test_status_names_the_engines(game) -> None:  # type: ignore[no-untyped-def]
    body = game.client.get("/api/game/status").json()
    assert body["gm"] == {"available": True, "reason": None, "name": "fake-gm"}
    assert body["tts"] == {"available": True, "reason": None, "engine": "fake-tts"}


def test_without_a_game_master_status_says_so_and_games_cannot_start(tmp_path: Path) -> None:
    app = create_app(tmp_path, analysis_queue=InlineAnalysisQueue(),
                     synthesizer=FakeSynthesizer(), game_master=NoGameMaster())
    with TestClient(app) as client:
        status = client.get("/api/game/status").json()
        assert status["gm"]["available"] is False and status["gm"]["reason"]
        resp = client.post("/api/game", json={"scenario_id": _scenario_id(client)})
        assert resp.status_code == 503
        assert resp.json()["detail"]["code"] == "gm_unavailable"
        assert client.get("/api/sessions").json() == []  # no half-created game left behind


def test_seed_scenarios_are_listed_by_language(game) -> None:  # type: ignore[no-untyped-def]
    english = game.client.get("/api/scenarios?language=en").json()
    assert len(english) >= 3 and all(s["language"] == "en" for s in english)
    assert {"title", "setting", "player_role", "goal", "characters", "is_seed"} <= set(english[0])
    assert len(game.client.get("/api/scenarios").json()) > len(english)


def test_scenarios_can_be_created_and_deleted_but_seeds_are_kept(game) -> None:  # type: ignore[no-untyped-def]
    body = {
        "title": "Mine", "setting": "A quiet library.", "player_role": "A visitor.",
        "goal": "Borrow a rare book.",
        "characters": [{"id": "librarian", "name": "Ada", "description": "Strict.",
                        "voice_slot": "female_1"}],
    }
    created = game.client.post("/api/scenarios", json=body)
    assert created.status_code == 201
    own = created.json()["id"]
    assert game.client.post("/api/scenarios", json={**body, "characters": []}).status_code == 422
    assert game.client.delete(f"/api/scenarios/{own}").status_code == 204
    assert game.client.delete(f"/api/scenarios/{own}").status_code == 404
    assert game.client.delete(f"/api/scenarios/{_scenario_id(game.client)}").status_code == 409


# --- starting a game ----------------------------------------------------------------------


def test_starting_a_game_returns_audio_for_the_opening_and_no_text(tmp_path: Path) -> None:
    opening = GMReply(
        (Segment("narrator", "Rain hammers the roof."), Segment("clerk", "We close soon.")),
        "ongoing",
    )
    harness = Harness(tmp_path, replies=[opening])
    with TestClient(harness.app) as client:
        body = _start(client)

    assert body["game_status"] == "ongoing"
    assert body["player_turns_used"] == 0 and body["max_player_turns"] == 14
    segments = body["turn"]["segments"]
    assert [(s["speaker"], s["name"]) for s in segments] == [("narrator", None), ("clerk", "Maren")]
    assert all(s["audio_url"] == f"/api/game/segments/{s['id']}/audio" for s in segments)
    # audio only during play: neither the lines nor the scenario text come back
    assert not _contains_text(body, "Rain hammers")
    assert not _contains_text(body, "We close soon")

    assert harness.gm.calls[0]["history"] == []
    assert harness.gm.calls[0]["player_turns_used"] == 0
    assert [c[1] for c in harness.tts.calls] == ["narrator", "female_1"]


def test_a_game_is_a_dialogue_session_with_a_reproducible_snapshot(game) -> None:  # type: ignore[no-untyped-def]
    body = _start(game.client, pause_threshold_ms=300)
    session = db.get_session(game.conn, body["session_id"])
    assert session is not None
    assert (session.mode, session.game_status, session.pause_threshold_ms) == (
        "dialogue", "ongoing", 300)
    assert session.language == "en" and session.scenario_id == _scenario_id(game.client)
    snapshot = json.loads(session.config_snapshot or "{}")
    assert snapshot["scenario"]["title"] == "The harbour permit"
    assert snapshot["game_master"] == "fake-gm" and snapshot["tts_engine"] == "fake-tts"


def test_unknown_scenario_is_a_404(game) -> None:  # type: ignore[no-untyped-def]
    assert game.client.post("/api/game", json={"scenario_id": 9999}).status_code == 404


def test_segment_audio_is_served_from_the_cache(game) -> None:  # type: ignore[no-untyped-def]
    segment = _start(game.client)["turn"]["segments"][0]
    synthesised = len(game.tts.calls)
    for _ in range(2):
        resp = game.client.get(segment["audio_url"])
        assert resp.status_code == 200 and resp.headers["content-type"] == "audio/wav"
        assert resp.content[:4] == b"RIFF"
    assert len(game.tts.calls) == synthesised
    assert game.client.get("/api/game/segments/9999/audio").status_code == 404


def test_a_line_that_could_not_be_synthesised_is_retried_when_its_audio_is_requested(game) -> None:  # type: ignore[no-untyped-def]
    game.tts.fail = True
    body = _start(game.client)  # the game still starts
    segment = body["turn"]["segments"][0]
    assert game.client.get(segment["audio_url"]).status_code == 503
    game.tts.fail = False
    assert game.client.get(segment["audio_url"]).status_code == 200


# --- taking a turn ------------------------------------------------------------------------


def test_a_spoken_turn_reaches_the_game_master_as_history(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    resp = _speak(game.client, started["session_id"], turn_meta={"pre_record_gap_ms": 840,
                                                                  "replay_count": 1})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["result"] == "reply" and body["player_turns_used"] == 1
    assert body["turn"]["turn_index"] == 2
    assert body["capture_verification"]["ok"] is True
    assert not _contains_text(body, "stamp")  # the player's transcript stays out of play

    history = game.gm.calls[1]["history"]
    assert [h.kind for h in history] == ["gm", "player"]
    assert history[1].text == "i need a stamp please"
    assert json.loads(history[0].text)["scene_status"] == "ongoing"
    assert game.gm.calls[1]["player_turns_used"] == 1

    turns = db.list_turns(game.conn, started["session_id"])
    assert [t.speaker_kind for t in turns] == ["gm", "player", "gm"]
    player = turns[1]
    assert (player.outcome, player.text) == ("spoken", "i need a stamp please")
    assert (player.pre_record_gap_ms, player.replay_count) == (840, 1)
    assert player.recording_id is not None


def test_turn_meta_is_optional(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    assert _speak(game.client, started["session_id"]).status_code == 200
    player = db.list_turns(game.conn, started["session_id"])[1]
    assert player.pre_record_gap_ms is None and player.replay_count == 0


def test_silence_is_not_sent_to_asr_or_to_the_game_master(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    resp = _speak(game.client, started["session_id"], audio=_silence())
    assert resp.status_code == 200
    assert resp.json()["result"] == "no_speech" and resp.json()["player_turns_used"] == 0
    assert game.transcriber.count == 0 and len(game.gm.calls) == 1
    turn = db.list_turns(game.conn, started["session_id"])[1]
    assert (turn.outcome, turn.analysis_status, turn.text) == ("no_speech", "skipped", None)

    # the player simply tries again, and the silent attempt is not part of the story
    assert _speak(game.client, started["session_id"]).json()["result"] == "reply"
    assert [h.kind for h in game.gm.calls[1]["history"]] == ["gm", "player"]


def test_speech_that_asr_cannot_transcribe_counts_as_no_speech(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    game.transcriber.words = []
    resp = _speak(game.client, started["session_id"])
    assert resp.json()["result"] == "no_speech"
    assert len(game.gm.calls) == 1


def test_the_scene_ends_when_the_game_master_resolves_it(tmp_path: Path) -> None:
    replies = [
        GMReply((Segment("narrator", "Opening."),), "ongoing"),
        GMReply((Segment("clerk", "Fine. Stamped."),), "resolved"),
    ]
    harness = Harness(tmp_path, replies=replies)
    with TestClient(harness.app) as client:
        started = _start(client)
        body = _speak(client, started["session_id"]).json()
        assert body["game_status"] == "resolved" and body["turn"]["scene_status"] == "resolved"
        assert _speak(client, started["session_id"]).status_code == 409
        session = db.get_session(harness.conn, started["session_id"])
        assert session is not None and session.game_status == "resolved"


def test_the_turn_cap_ends_a_scene_the_game_master_left_open(game) -> None:  # type: ignore[no-untyped-def]
    own = game.client.post("/api/scenarios", json={
        "title": "Short", "setting": "s", "player_role": "r", "goal": "g",
        "max_player_turns": 6,
        "characters": [{"id": "a", "name": "A", "description": "d", "voice_slot": "male_1"}],
    }).json()["id"]
    session_id = game.client.post("/api/game", json={"scenario_id": own}).json()["session_id"]
    statuses = [_speak(game.client, session_id).json()["game_status"] for _ in range(6)]
    assert statuses == ["ongoing"] * 5 + ["turn_cap"]
    assert game.gm.calls[-1]["player_turns_used"] == 6
    assert game.gm.calls[-1]["max_player_turns"] == 6
    assert _speak(game.client, session_id).status_code == 409


def test_game_master_outage_keeps_the_turn_and_advance_recovers(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    sid = started["session_id"]
    game.gm.fail_next = GMUnavailable("rate limited")
    resp = _speak(game.client, sid)
    assert resp.status_code == 503
    assert resp.json()["detail"] == {"code": "gm_unavailable", "message": "rate limited",
                                     "retryable": True}
    assert [t.speaker_kind for t in db.list_turns(game.conn, sid)] == ["gm", "player"]

    # the recording is not asked for again: speaking now would orphan the kept turn
    assert _speak(game.client, sid).status_code == 409

    recovered = game.client.post(f"/api/game/{sid}/advance")
    assert recovered.status_code == 200 and recovered.json()["result"] == "reply"
    assert [t.speaker_kind for t in db.list_turns(game.conn, sid)] == ["gm", "player", "gm"]
    assert game.transcriber.count == 1


def test_a_useless_game_master_answer_is_a_502(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    game.gm.fail_next = GMFailed("refused")
    resp = _speak(game.client, started["session_id"])
    assert resp.status_code == 502 and resp.json()["detail"]["code"] == "gm_failed"


def test_advance_does_nothing_when_the_game_master_has_already_answered(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    again = game.client.post(f"/api/game/{started['session_id']}/advance").json()
    assert again["turn"] == started["turn"]
    assert len(game.gm.calls) == 1


def test_ending_a_game_early_marks_it_abandoned(game) -> None:  # type: ignore[no-untyped-def]
    sid = _start(game.client)["session_id"]
    assert game.client.post(f"/api/game/{sid}/end").json()["game_status"] == "abandoned"
    assert _speak(game.client, sid).status_code == 409
    # ending a finished game does not rewrite how it finished
    assert game.client.post(f"/api/game/{sid}/end").json()["game_status"] == "abandoned"


def test_game_routes_refuse_drill_sessions_and_unknown_ones(game) -> None:  # type: ignore[no-untyped-def]
    drill = game.client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    assert _speak(game.client, drill).status_code == 409
    assert game.client.post(f"/api/game/{drill}/advance").status_code == 409
    assert _speak(game.client, 9999).status_code == 404


def test_an_oversized_upload_is_refused_before_any_work(game) -> None:  # type: ignore[no-untyped-def]
    sid = _start(game.client)["session_id"]
    resp = _speak(game.client, sid, audio=b"RIFF" + b"\x00" * (17 * 1024 * 1024))
    assert resp.status_code == 413
    assert len(db.list_turns(game.conn, sid)) == 1


def test_drill_views_stay_closed_to_game_recordings(game) -> None:  # type: ignore[no-untyped-def]
    sid = _start(game.client)["session_id"]
    _speak(game.client, sid)
    recording_id = db.list_turns(game.conn, sid)[1].recording_id
    assert game.client.get(f"/api/recordings/{recording_id}/speaking").status_code == 409
    series = game.client.get("/api/trends/spontaneous").json()["series"]
    assert series == {}


# --- deferred analysis --------------------------------------------------------------------


def test_analysis_is_deferred_and_writes_the_same_rows_as_mode_b(tmp_path: Path) -> None:
    from loquor.modeb.pipeline import annotate_transcript

    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, queue=queue)
    with TestClient(harness.app) as client:
        sid = _start(client)["session_id"]
        assert _speak(client, sid).status_code == 200  # the reply did not wait for analysis
        turn = db.list_turns(harness.conn, sid)[1]
        assert turn.analysis_status == "pending" and turn.recording_id is not None
        assert db.get_transcript_words(harness.conn, turn.recording_id) == []
        assert db.get_nuclei(harness.conn, turn.recording_id) == []

        queue.drain()

        turn = db.list_turns(harness.conn, sid)[1]
        assert turn.analysis_status == "done" and turn.analysis_error is None
        assert turn.recording_id is not None
        recording = db.get_recording(harness.conn, turn.recording_id)
        assert recording is not None
        expected = annotate_transcript(
            Path(recording.wav_path), harness.transcriber.words, FakeAligner(), FakeAnnotator()
        )
        assert db.get_transcript_words(harness.conn, turn.recording_id) == expected
        assert db.get_nuclei(harness.conn, turn.recording_id) != []
        assert harness.transcriber.count == 1  # annotated from the stored words, not re-transcribed


def test_a_failed_analysis_is_recorded_and_can_be_retried(tmp_path: Path) -> None:
    class BrokenAligner:
        broken = True

        def align(self, wav_path, words):  # type: ignore[no-untyped-def]
            if self.broken:
                raise RuntimeError("alignment exploded")
            return FakeAligner().align(wav_path, words)

    aligner = BrokenAligner()
    harness = Harness(tmp_path, aligner=aligner)
    with TestClient(harness.app) as client:
        sid = _start(client)["session_id"]
        assert _speak(client, sid).status_code == 200  # the story is not held up by it
        turn = db.list_turns(harness.conn, sid)[1]
        assert turn.analysis_status == "failed"
        assert "alignment exploded" in (turn.analysis_error or "")

        aligner.broken = False
        assert client.post(f"/api/game/{sid}/analysis/retry").json() == {"requeued": 1}
        assert db.list_turns(harness.conn, sid)[1].analysis_status == "done"


def test_turns_left_unanalysed_by_a_crash_are_requeued_at_start(tmp_path: Path) -> None:
    first = Harness(tmp_path, queue=ManualAnalysisQueue())
    with TestClient(first.app) as client:
        sid = _start(client)["session_id"]
        _speak(client, sid)
        assert db.list_turns(first.conn, sid)[1].analysis_status == "pending"
    # the process dies with the job still queued; a new one starts on the same data

    second = Harness(tmp_path)
    with TestClient(second.app):
        assert db.list_turns(second.conn, sid)[1].analysis_status == "done"


def test_analysis_is_queued_after_the_reply_so_it_runs_while_the_player_listens(
    tmp_path: Path,
) -> None:
    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, queue=queue)
    queued_when_asked: list[int] = []
    original = harness.gm.reply

    def watching(*args, **kwargs):  # type: ignore[no-untyped-def]
        queued_when_asked.append(len(queue.jobs))
        return original(*args, **kwargs)  # type: ignore[no-untyped-call]

    harness.gm.reply = watching  # type: ignore[method-assign]
    with TestClient(harness.app) as client:
        sid = _start(client)["session_id"]
        assert _speak(client, sid).status_code == 200
    assert queued_when_asked == [0, 0]  # nothing competes with the game master or the voices
    assert len(queue.jobs) == 1


def test_analysis_is_still_queued_when_the_game_master_fails(tmp_path: Path) -> None:
    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, queue=queue)
    with TestClient(harness.app) as client:
        sid = _start(client)["session_id"]
        harness.gm.fail_next = GMUnavailable("down")
        assert _speak(client, sid).status_code == 503
        assert len(queue.jobs) == 1
        queue.drain()
        assert db.list_turns(harness.conn, sid)[1].analysis_status == "done"


# --- the script, after play ----------------------------------------------------------------


def test_the_report_holds_the_script_that_play_kept_off_screen(tmp_path: Path) -> None:
    replies = [
        GMReply((Segment("narrator", "Rain hammers the roof."),
                 Segment("clerk", "We close soon.")), "ongoing"),
        GMReply((Segment("clerk", "Fine. Stamped."),), "resolved"),
    ]
    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, replies=replies, queue=queue)
    with TestClient(harness.app) as client:
        sid = _start(client)["session_id"]
        _speak(client, sid, audio=_silence())
        _speak(client, sid, turn_meta={"pre_record_gap_ms": 700, "replay_count": 2})

        report = client.get(f"/api/game/{sid}/report").json()
        assert report["game_status"] == "resolved"
        assert report["scenario"]["title"] == "The harbour permit"
        assert report["scenario"]["goal"]
        assert (report["game_master"], report["tts_engine"]) == ("fake-gm", "fake-tts")
        assert (report["player_turns_used"], report["max_player_turns"]) == (1, 14)
        assert report["analysis"] == {"done": 0, "pending": 1, "failed": 0, "skipped": 1}
        assert report["partial"] is True

        opening, silent, spoken, closing = report["script"]
        assert opening["kind"] == "gm"
        assert [(s["speaker"], s["name"], s["text"]) for s in opening["segments"]] == [
            ("narrator", None, "Rain hammers the roof."), ("clerk", "Maren", "We close soon.")]
        assert opening["segments"][0]["audio_url"].startswith("/api/game/segments/")
        assert (silent["kind"], silent["outcome"], silent["text"]) == ("player", "no_speech", None)
        assert spoken["text"] == "i need a stamp please"
        assert (spoken["analysis_status"], spoken["pre_record_gap_ms"], spoken["replay_count"]) == (
            "pending", 700, 2)
        assert spoken["audio_url"] == f"/api/recordings/{spoken['recording_id']}/audio"
        assert client.get(spoken["audio_url"]).status_code == 200
        assert closing["scene_status"] == "resolved"

        queue.drain()
        after = client.get(f"/api/game/{sid}/report").json()
        assert after["analysis"]["done"] == 1 and after["partial"] is False
        assert after["script"][2]["analysis_status"] == "done"


def test_the_report_is_only_for_games(game) -> None:  # type: ignore[no-untyped-def]
    drill = game.client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    assert game.client.get(f"/api/game/{drill}/report").status_code == 409
    assert game.client.get("/api/game/9999/report").status_code == 404


# --- warming up ----------------------------------------------------------------------------


def test_starting_a_game_warms_the_asr_model_while_the_opening_is_written(
    tmp_path: Path,
) -> None:
    import threading

    harness = Harness(tmp_path)
    warmed = threading.Event()
    harness.transcriber.warm_up = warmed.set  # type: ignore[attr-defined]
    with TestClient(harness.app) as client:
        _start(client)
        assert warmed.wait(timeout=5)
    assert harness.transcriber.count == 0  # loaded, not used


def test_a_failed_warm_up_does_not_stop_the_game(tmp_path: Path) -> None:
    harness = Harness(tmp_path)

    def broken() -> None:
        raise RuntimeError("no model")

    harness.transcriber.warm_up = broken  # type: ignore[attr-defined]
    with TestClient(harness.app) as client:
        sid = _start(client)["session_id"]
        assert _speak(client, sid).status_code == 200


# --- voices do not hold the turn up ---------------------------------------------------------

THREE_LINES = GMReply(
    (Segment("narrator", "Rain hammers the roof."), Segment("clerk", "We close soon."),
     Segment("dockhand", "Evening, stranger.")), "ongoing")


def test_only_the_first_line_is_voiced_before_the_reply_returns(tmp_path: Path) -> None:
    speech = ManualAnalysisQueue()
    harness = Harness(tmp_path, replies=[THREE_LINES], speech_queue=speech)
    with TestClient(harness.app) as client:
        body = _start(client)
        segments = body["turn"]["segments"]
        assert [c[0] for c in harness.tts.calls] == ["Rain hammers the roof."]
        stored = [db.get_segment(harness.conn, s["id"]) for s in segments]
        assert stored[0] is not None and stored[0].audio_path is not None
        assert all(s is not None and s.audio_path is None for s in stored[1:])

        speech.drain()  # what the background worker does while the first line plays
        assert [c[0] for c in harness.tts.calls] == [
            "Rain hammers the roof.", "We close soon.", "Evening, stranger."]
        for segment in segments:
            assert client.get(segment["audio_url"]).status_code == 200
        assert len(harness.tts.calls) == 3  # served from the cache


def test_a_line_asked_for_early_is_voiced_once(tmp_path: Path) -> None:
    speech = ManualAnalysisQueue()
    harness = Harness(tmp_path, replies=[THREE_LINES], speech_queue=speech)
    with TestClient(harness.app) as client:
        segments = _start(client)["turn"]["segments"]
        # the player's browser reaches line two before the background worker does
        assert client.get(segments[1]["audio_url"]).status_code == 200
        speech.drain()
        voiced = [c[0] for c in harness.tts.calls]
        assert voiced.count("We close soon.") == 1
        assert sorted(voiced) == sorted(
            ["Rain hammers the roof.", "We close soon.", "Evening, stranger."])


def test_a_line_that_fails_in_the_background_is_retried_when_asked_for(tmp_path: Path) -> None:
    speech = ManualAnalysisQueue()
    harness = Harness(tmp_path, replies=[THREE_LINES], speech_queue=speech)
    with TestClient(harness.app) as client:
        segments = _start(client)["turn"]["segments"]
        harness.tts.fail = True
        speech.drain()  # must not raise: nobody is listening to a background worker
        stored = db.get_segment(harness.conn, segments[2]["id"])
        assert stored is not None and stored.audio_path is None
        harness.tts.fail = False
        assert client.get(segments[2]["audio_url"]).status_code == 200


def test_starting_a_game_warms_the_voices_for_its_language(tmp_path: Path) -> None:
    import threading

    harness = Harness(tmp_path)
    warmed: list[str] = []
    done = threading.Event()

    def warm_up(language: str) -> None:
        warmed.append(language)
        done.set()

    harness.tts.warm_up = warm_up  # type: ignore[attr-defined]
    with TestClient(harness.app) as client:
        _start(client)
        assert done.wait(timeout=5)
    assert warmed == ["en"]


# --- where the time goes -------------------------------------------------------------------


def test_replies_say_how_long_each_stage_took_and_nothing_about_what_was_said(game) -> None:  # type: ignore[no-untyped-def]
    started = _start(game.client)
    assert set(started["timings_ms"]) == {"game_master", "first_voice"}
    body = _speak(game.client, started["session_id"]).json()
    timings = body["timings_ms"]
    assert set(timings) == {"ingest", "asr", "game_master", "first_voice"}
    assert all(isinstance(v, int) and v >= 0 for v in timings.values())
    silent = _speak(game.client, started["session_id"], audio=_silence()).json()
    assert set(silent["timings_ms"]) == {"ingest", "asr"}


def test_the_voices_are_warmed_before_the_asr_model(tmp_path: Path) -> None:
    # The voices are needed as soon as the opening is written; ASR only once the player
    # speaks. Loads take turns (loquor.loading), so the order decides who waits.
    import threading
    import time

    harness = Harness(tmp_path)
    order: list[str] = []
    done = threading.Event()

    def warm_voices(language: str) -> None:
        time.sleep(0.05)
        order.append("voices")

    def warm_asr() -> None:
        order.append("asr")
        done.set()

    harness.tts.warm_up = warm_voices  # type: ignore[attr-defined]
    harness.transcriber.warm_up = warm_asr  # type: ignore[attr-defined]
    with TestClient(harness.app) as client:
        _start(client)
        assert done.wait(timeout=5)
    assert order == ["voices", "asr"]


# --- metrics in the report, and dialogue trends -------------------------------------------


def _played_game(harness: Harness, client: TestClient, turns: int = 2) -> int:
    sid = _start(client)["session_id"]
    for _ in range(turns):
        assert _speak(client, sid, turn_meta={"pre_record_gap_ms": 600, "replay_count": 0}
                      ).status_code == 200
    client.post(f"/api/game/{sid}/end")
    return int(sid)


def test_the_report_carries_pooled_metrics_computed_from_the_raw_rows(game) -> None:  # type: ignore[no-untyped-def]
    sid = _played_game(game, game.client)
    report = game.client.get(f"/api/game/{sid}/report").json()
    metrics = report["metrics"]
    assert metrics["turn_count"] == 2
    assert metrics["total_syllables"] == 2 * 5  # the fake transcript: 5 one-syllable words
    assert metrics["speech_rate"] > 0 and metrics["mean_length_of_run"] is not None
    assert set(metrics["latency"]) >= {"median_ms", "mean_ms", "measured", "flagged", "caveat"}
    assert metrics["low_data"] is True
    assert report["threshold_ms"] == 250
    assert report["language_caveat"] is None
    # per-turn detail for the timelines, from the same rows
    spoken = [line for line in report["script"] if line["kind"] == "player"]
    first = spoken[0]
    assert first["intervals"] and "pause_locations" in first
    onset = first["intervals"][0]
    expected = 600 + (onset["end_ms"] if onset["kind"] == "silence" else onset["start_ms"])
    assert first["latency"]["latency_ms"] == expected


def test_the_threshold_can_be_recomputed_at_read_time(game) -> None:  # type: ignore[no-untyped-def]
    sid = _played_game(game, game.client)
    low = game.client.get(f"/api/game/{sid}/report?threshold_ms=100").json()["metrics"]
    high = game.client.get(f"/api/game/{sid}/report?threshold_ms=5000").json()["metrics"]
    assert high["pause_count"] == 0 and low["pause_count"] >= high["pause_count"]


def test_pending_turns_are_left_out_of_the_metrics_and_the_report_says_so(tmp_path: Path) -> None:
    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, queue=queue)
    with TestClient(harness.app) as client:
        sid = _played_game(harness, client, turns=1)
        report = client.get(f"/api/game/{sid}/report").json()
        assert report["partial"] is True and report["metrics"]["turn_count"] == 0
        queue.drain()
        report = client.get(f"/api/game/{sid}/report").json()
        assert report["partial"] is False and report["metrics"]["turn_count"] == 1


def test_french_games_carry_a_language_caveat(game) -> None:  # type: ignore[no-untyped-def]
    scenario = _scenario_id(game.client, "fr")
    sid = game.client.post("/api/game", json={"scenario_id": scenario}).json()["session_id"]
    _speak(game.client, sid)
    report = game.client.get(f"/api/game/{sid}/report").json()
    assert report["language_caveat"] and "English" in report["language_caveat"]


def test_dialogue_trends_are_one_point_per_session_and_walled_off(game) -> None:  # type: ignore[no-untyped-def]
    first = _played_game(game, game.client)
    second = _played_game(game, game.client)
    drill = game.client.post("/api/sessions", json={"mode": "spontaneous"}).json()["id"]
    game.client.post(f"/api/sessions/{drill}/recordings",
                     files={"audio": ("r.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
                     data={"capture_meta": json.dumps(GOOD_CAPTURE)})

    body = game.client.get("/api/game/trends").json()
    assert body["mode"] == "dialogue"
    series = body["series"]
    assert "response_latency_ms" in series and "speech_rate" in series
    for points in series.values():
        assert {p["session_id"] for p in points} <= {first, second}
        assert all("recording_id" not in p for p in points)
    # low-data sessions are hollow points, still plotted
    assert all(p["low_data"] is True for p in series["speech_rate"])

    drills = game.client.get("/api/trends/spontaneous").json()["series"]
    assert "response_latency_ms" not in drills
    ids = {p["recording_id"] for points in drills.values() for p in points}
    assert first not in ids and second not in ids  # game session ids never leak either


def test_partial_and_french_sessions_are_left_out_of_dialogue_trends(tmp_path: Path) -> None:
    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, queue=queue)
    with TestClient(harness.app) as client:
        pending = _played_game(harness, client, turns=1)
        assert client.get("/api/game/trends").json()["series"] == {}
        queue.drain()
        body = client.get("/api/game/trends").json()
        plotted = {p["session_id"] for p in body["series"]["speech_rate"]}
        assert plotted == {pending}

        scenario = _scenario_id(client, "fr")
        french = client.post("/api/game", json={"scenario_id": scenario}).json()["session_id"]
        _speak(client, french, turn_meta={"pre_record_gap_ms": 400, "replay_count": 0})
        client.post(f"/api/game/{french}/end")
        queue.drain()
        series = client.get("/api/game/trends").json()["series"]
        assert french not in {p["session_id"] for p in series["speech_rate"]}
        assert french in {p["session_id"] for p in series["response_latency_ms"]}


# --- pronunciation per turn -----------------------------------------------------------------


def test_an_analysed_turn_can_be_assessed_for_pronunciation(game) -> None:  # type: ignore[no-untyped-def]
    sid = _played_game(game, game.client, turns=1)
    recording_id = db.list_turns(game.conn, sid)[1].recording_id
    resp = game.client.post(f"/api/recordings/{recording_id}/pronunciation", json={})
    assert resp.status_code == 200, resp.text
    assert [w["word"] for w in resp.json()["words"]] == ["i", "need", "a", "stamp", "please"]
    assert game.client.get(f"/api/recordings/{recording_id}/pronunciation").status_code == 200


def test_a_turn_still_being_analysed_cannot_be_assessed_yet(tmp_path: Path) -> None:
    queue = ManualAnalysisQueue()
    harness = Harness(tmp_path, queue=queue)
    with TestClient(harness.app) as client:
        sid = _played_game(harness, client, turns=1)
        recording_id = db.list_turns(harness.conn, sid)[1].recording_id
        resp = client.post(f"/api/recordings/{recording_id}/pronunciation", json={})
        assert resp.status_code == 409 and "analys" in resp.json()["detail"]
        queue.drain()
        resp = client.post(f"/api/recordings/{recording_id}/pronunciation", json={})
        assert resp.status_code == 200


def test_read_aloud_recordings_are_still_refused(game) -> None:  # type: ignore[no-untyped-def]
    text = {"title": "T", "body": "hello world"}
    text_id = game.client.post("/api/texts", json=text).json()["id"]
    session = {"mode": "read_aloud", "text_id": text_id}
    sid = game.client.post("/api/sessions", json=session).json()["id"]
    rec = game.client.post(f"/api/sessions/{sid}/recordings",
                           files={"audio": ("r.wav", FIXTURE_WAV.read_bytes(), "audio/wav")},
                           data={"capture_meta": json.dumps(GOOD_CAPTURE)}).json()["id"]
    assert game.client.post(f"/api/recordings/{rec}/pronunciation", json={}).status_code == 409
