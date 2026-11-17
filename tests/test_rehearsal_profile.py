"""Rehearsal profiles: the Portuguese default is what every call site gets with no argument;
the English one changes language, crutch words, the coach's text and every message."""

import json
import subprocess
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeClaude, FakeTranscriber, ManualAnalysisQueue, _result

from loquor.analysis_queue import InlineAnalysisQueue
from loquor.rehearsal import db as rdb
from loquor.rehearsal.feedback import (
    FEEDBACK_SCHEMA,
    ClaudeFeedback,
    FeedbackFailed,
    FeedbackRequest,
    FeedbackSlide,
    FeedbackUnavailable,
    NoFeedback,
    feedback_from_env,
    feedback_request_text,
    parse_feedback,
    system_prompt,
)
from loquor.rehearsal.metrics import CRUTCH_CAVEAT, CRUTCH_WORDS, crutch_counts, totals
from loquor.rehearsal.profile import ENGLISH, PORTUGUESE, RehearsalMessages
from loquor.rehearsal.report import build_report
from loquor.rehearsal.routes import content_disposition
from loquor.rehearsal.script import Script, ScriptSlide
from loquor.rehearsal.service import (
    DUPLICATE_SEGMENT,
    LANGUAGE,
    SAME_TEXT,
    TAKE_IN_PROGRESS,
    InvalidText,
    RehearsalConflict,
    RehearsalService,
    ScriptUnavailable,
    SegmentDuplicate,
)

FIXTURES = Path(__file__).parent / "fixtures"
SPEECH = (FIXTURES / "speech_gaps.wav").read_bytes()
GOOD = {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False,
        "sampleRate": 48000}
REPLY = {
    "overall": {"strengths": ["Clear opening."], "issues": [], "suggestions": []},
    "slides": [{"n": 1, "coverage": "completa", "missed_points": [], "digressions": [],
                "note": "Good."}],
}


class LanguageTranscriber(FakeTranscriber):
    language: str | None = None

    def transcribe(self, wav_path: Path, language: str = "en") -> Any:
        self.language = language
        return super().transcribe(wav_path, language)


def _request() -> FeedbackRequest:
    return FeedbackRequest([
        FeedbackSlide(1, "Opening", 20, 21.6, "Good morning.", "good morning", "spoken",
                      edited=True),
        FeedbackSlide(2, "Gap", 5, 0.0, "Next.", None, "skipped"),
        FeedbackSlide(3, "Body", 30, 12.0, "First point.", "", "no_speech"),
        FeedbackSlide(4, "End", 10, 3.0, "Thanks.", None, "failed"),
        FeedbackSlide(5, "Lost", 10, 0.0, "Gone.", None, "unrecorded"),
    ])


def _option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


# the default is the Portuguese profile


def test_module_constants_are_the_portuguese_profile() -> None:
    assert LANGUAGE == PORTUGUESE.language == "pt"
    assert CRUTCH_WORDS == ("né", "tipo", "basicamente", "então", "assim", "ok")
    assert PORTUGUESE.crutch_caveat == CRUTCH_CAVEAT
    assert DUPLICATE_SEGMENT == "segmento já recebido"
    assert SAME_TEXT == "texto igual ao atual"
    assert TAKE_IN_PROGRESS == "Há um ensaio em andamento."


def test_defaults_take_the_portuguese_profile() -> None:
    assert system_prompt() == system_prompt(PORTUGUESE)
    assert feedback_request_text(_request()) == feedback_request_text(_request(), PORTUGUESE)
    assert ClaudeFeedback(runner=FakeClaude()).profile is PORTUGUESE
    assert NoFeedback().profile is PORTUGUESE
    assert content_disposition("ensaio—final.md").startswith(
        'attachment; filename="roteiro.md"')


def test_profiles_fill_every_message_and_status() -> None:
    for profile in (PORTUGUESE, ENGLISH):
        for f in fields(RehearsalMessages):
            assert getattr(profile.messages, f.name)
        assert set(profile.feedback.status_text) == {"no_speech", "skipped", "failed",
                                                     "unrecorded"}
        assert all(" " not in w for w in profile.crutch_words)  # the matcher is per token


# English: metrics


def test_english_crutch_words_count_fillers_and_bracketed_tags() -> None:
    words = ["So,", "um", "[UM]", "[UH]", "like", "I", "LIKE", "it,", "right?", "Okay.", "OK",
             "né", "tipo"]
    assert crutch_counts(words, ENGLISH.crutch_words) == {
        "um": 2, "uh": 1, "like": 2, "so": 1, "okay": 1, "right": 1,
    }
    # the Portuguese list counts none of them, not even "um" (an article in Portuguese)
    assert crutch_counts(words) == {"né": 1, "tipo": 1, "ok": 1}


def test_english_totals_carry_the_english_caveat() -> None:
    script = Script("t", [ScriptSlide(1, "S1", 10, "x", 1)], [], 10)
    t = totals(script, [], 250, ["um", "so"], ENGLISH.crutch_words, ENGLISH.crutch_caveat)
    assert t.crutch_words == {"um": 1, "so": 1}
    assert t.crutch_caveat.startswith("Estimated count")
    assert totals(script, [], 250, ["um", "né"]).crutch_words == {"né": 1}


# English: service


def make(tmp_path: Path, transcriber: Any = None, queue: Any = None) -> tuple[
    RehearsalService, Any
]:
    script = tmp_path / "talk.md"
    script.write_text((FIXTURES / "jurix" / "talk.md").read_text("utf-8"), "utf-8")
    rec = tmp_path / "rec"
    rec.mkdir()
    tr = transcriber or FakeTranscriber()
    svc = RehearsalService(
        db_path=tmp_path / "r.db",
        recordings_dir=rec,
        script_path=script,
        get_transcriber=lambda: tr,
        queue=queue or InlineAnalysisQueue(),
        feedback=NoFeedback(ENGLISH),
        profile=ENGLISH,
    )
    return svc, rdb.connect(tmp_path / "r.db")


def test_english_service_passes_en_to_asr_and_stores_it(tmp_path: Path) -> None:
    tr = LanguageTranscriber()
    q = ManualAnalysisQueue()
    svc, conn = make(tmp_path, tr, q)
    sid = svc.start(conn, 250)
    svc.submit_segment(conn, sid, SPEECH, GOOD, 1, 1, 0, 500)
    q.drain()
    session = rdb.get_session(conn, sid)
    assert session is not None and session.language == "en"
    assert tr.language == "en"


def test_english_service_messages(tmp_path: Path) -> None:
    svc, conn = make(tmp_path)
    sid = svc.start(conn, 250)
    svc.submit_segment(conn, sid, SPEECH, GOOD, 1, 1, 0, 500)
    with pytest.raises(SegmentDuplicate, match="^segment already received$"):
        svc.submit_segment(conn, sid, SPEECH, GOOD, 1, 1, 0, 500)
    with pytest.raises(RehearsalConflict, match="^Slide 99 is not in the script.$"):
        svc.submit_segment(conn, sid, SPEECH, GOOD, 99, 1, 0, 500)
    current = svc.load_script(conn).slides[0].text
    with pytest.raises(RehearsalConflict, match="^same as the current text$"):
        svc.edit_slide(conn, sid, 1, 1, 0, current)
    with pytest.raises(InvalidText, match="^Invalid text: no line may start with '## '"):
        svc.edit_slide(conn, sid, 1, 1, 0, "## New block")
    with pytest.raises(InvalidText, match="^The text cannot be empty.$"):
        svc.edit_slide(conn, sid, 1, 1, 0, "   ")
    with pytest.raises(RehearsalConflict, match="^A take is in progress.$"):
        svc.edit_script_slide(conn, 1, "Another text.")
    svc.finish(conn, sid)
    with pytest.raises(RehearsalConflict, match="^The session is not recording.$"):
        svc.finish(conn, sid)
    session = rdb.get_session(conn, sid)
    assert session is not None and session.feedback_error == "No feedback configured."


def test_english_service_without_script(tmp_path: Path) -> None:
    svc = RehearsalService(
        db_path=tmp_path / "r.db", recordings_dir=tmp_path, script_path=None,
        get_transcriber=FakeTranscriber, queue=InlineAnalysisQueue(),
        feedback=NoFeedback(ENGLISH), profile=ENGLISH,
    )
    with pytest.raises(ScriptUnavailable, match="LOQUOR_JURIX_DIR"):
        svc.load_script(rdb.connect(tmp_path / "r.db"))


def test_english_report_counts_english_crutch_words(tmp_path: Path) -> None:
    tr = FakeTranscriber([("so", 0, 100), ("um", 150, 250), ("right", 300, 400)])
    svc, conn = make(tmp_path, tr)
    sid = svc.start(conn, 250)
    svc.submit_segment(conn, sid, SPEECH, GOOD, 1, 1, 0, 500)
    session = rdb.get_session(conn, sid)
    assert session is not None
    segments = rdb.list_segments(conn, sid)
    report = build_report(session, segments, lambda i: rdb.get_intervals(conn, i), 250, (),
                          ENGLISH)
    assert report.totals.crutch_words == {"so": 1, "um": 1, "right": 1}
    assert report.totals.crutch_caveat == ENGLISH.crutch_caveat


# English: feedback


def test_english_request_text_uses_english_labels_and_markers() -> None:
    text = feedback_request_text(_request(), ENGLISH)
    assert text.startswith(
        "S1 — Opening (planned 0:20, spoken 0:22)\nSCRIPT (edited during this take):\n"
        "Good morning.\nTRANSCRIPT:\ngood morning"
    )
    for marker in ("(skipped)", "(no speech)", "(transcription failed)", "(not recorded)"):
        assert marker in text
    assert "ROTEIRO" not in text and "TRANSCRIÇÃO" not in text and "planejado" not in text


def test_english_prompt_keeps_the_coverage_codes_and_markers() -> None:
    prompt = system_prompt(ENGLISH)
    assert "Answer in English." in prompt and "[UM]" in prompt
    for word in ('"completa"', '"parcial"', '"omitida"', "(skipped)", "(no speech)",
                 "(transcription failed)", "(not recorded)"):
        assert word in prompt
    enum = FEEDBACK_SCHEMA["properties"]["slides"]["items"]["properties"]["coverage"]["enum"]
    assert enum == ["completa", "parcial", "omitida"]


def test_english_claude_feedback_sends_the_english_prompt_through_the_shared_cli() -> None:
    claude = FakeClaude(stdout=_result(structured_output=REPLY))
    provider = ClaudeFeedback(runner=claude, profile=ENGLISH)
    verdict = provider.assess(_request())
    args = claude.calls[0]["args"]
    assert _option(args, "--system-prompt") == system_prompt(ENGLISH)
    assert _option(args, "--tools") == ""
    assert claude.calls[0]["kwargs"]["input"] == feedback_request_text(_request(), ENGLISH)
    assert verdict.overall.strengths == ["Clear opening."]


def test_english_feedback_errors() -> None:
    with pytest.raises(FeedbackUnavailable, match="^Claude Code is not installed.$"):
        ClaudeFeedback(runner=FakeClaude(raises=FileNotFoundError()),
                       profile=ENGLISH).assess(_request())
    with pytest.raises(FeedbackUnavailable, match="^The feedback took too long.$"):
        ClaudeFeedback(runner=FakeClaude(raises=subprocess.TimeoutExpired(["claude"], 300)),
                       profile=ENGLISH).assess(_request())
    with pytest.raises(FeedbackFailed, match="^The feedback failed.$"):
        ClaudeFeedback(runner=FakeClaude(stdout="not json"), profile=ENGLISH).assess(_request())
    with pytest.raises(FeedbackFailed, match="unexpected format"):
        parse_feedback({**REPLY, "score": 1}, ENGLISH)
    with pytest.raises(FeedbackUnavailable, match="^No feedback configured.$"):
        NoFeedback(ENGLISH).assess(_request())
    provider = ClaudeFeedback(binary="definitely-not-a-claude-binary", runner=FakeClaude(),
                              profile=ENGLISH)
    assert provider.unavailable_reason() == "Claude Code is not installed."


def test_feedback_from_env_honours_the_off_switch_for_english() -> None:
    off = feedback_from_env({"LOQUOR_REHEARSAL_FEEDBACK": ""}, ENGLISH)
    assert isinstance(off, NoFeedback) and off.profile is ENGLISH
    on = feedback_from_env({"LOQUOR_REHEARSAL_MODEL": "sonnet"}, ENGLISH)
    assert isinstance(on, ClaudeFeedback) and on.profile is ENGLISH
    assert on.name == "claude-code:sonnet"


def test_english_download_fallback_name() -> None:
    header = content_disposition("talk—v2.md", ENGLISH.download_fallback)
    assert header.startswith('attachment; filename="script.md"')
    assert json.dumps(header)  # latin-1 safe header text
