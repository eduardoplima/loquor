import json
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeTranscriber, ManualAnalysisQueue, wav_bytes

from loquor.analysis_queue import InlineAnalysisQueue
from loquor.rehearsal import db as rdb
from loquor.rehearsal.feedback import (
    Feedback,
    FeedbackFailed,
    FeedbackOverall,
    FeedbackRequest,
    FeedbackUnavailable,
)
from loquor.rehearsal.script import Script, parse_script, script_from_json, script_to_json
from loquor.rehearsal.service import (
    MAX_UPLOAD_BYTES,
    TAKE_IN_PROGRESS,
    InvalidText,
    RehearsalConflict,
    RehearsalNotFound,
    RehearsalService,
    ScriptUnavailable,
    SegmentDuplicate,
    UploadTooLarge,
    session_final_script,
)

FIXTURE = Path(__file__).parent / "fixtures" / "rehearsal_script.md"
SPEECH = (Path(__file__).parent / "fixtures" / "speech_gaps.wav").read_bytes()
GOOD = {
    "echoCancellation": False,
    "noiseSuppression": False,
    "autoGainControl": False,
    "sampleRate": 48000,
}


class FakeFeedback:
    name = "fake-feedback"

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.requests: list[FeedbackRequest] = []

    def assess(self, request: FeedbackRequest) -> Feedback:
        self.requests.append(request)
        if self.error:
            raise self.error
        return Feedback(FeedbackOverall(["bom"], [], []), [])


class RaisingTranscriber:
    def transcribe(self, wav_path: Path, language: str = "en") -> Any:
        raise RuntimeError("boom")


class FlakyTranscriber(FakeTranscriber):
    """Raises until `broken` is cleared."""

    broken = True

    def transcribe(self, wav_path: Path, language: str = "en") -> Any:
        if self.broken:
            raise RuntimeError("boom")
        return super().transcribe(wav_path, language)


class UnavailableFeedback(FakeFeedback):
    def unavailable_reason(self) -> str | None:
        return "Claude Code não está instalado."


class CountingTranscriber(FakeTranscriber):
    calls = 0
    language: str | None = None

    def transcribe(self, wav_path: Path, language: str = "en") -> Any:
        self.calls += 1
        self.language = language
        return super().transcribe(wav_path, language)


def make(
    tmp_path: Path,
    queue: Any = None,
    transcriber: Any = None,
    feedback: Any = None,
    script_path: Path | None = None,
    use_default_script: bool = True,
) -> tuple[RehearsalService, Any, Any]:
    if script_path is None and use_default_script:
        script_path = tmp_path / "roteiro.md"
        script_path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    rec = tmp_path / "rec"
    rec.mkdir(exist_ok=True)
    tr = transcriber or FakeTranscriber()
    fb = feedback or FakeFeedback()
    svc = RehearsalService(
        db_path=tmp_path / "r.db",
        recordings_dir=rec,
        script_path=script_path,
        get_transcriber=lambda: tr,
        queue=queue or InlineAnalysisQueue(),
        feedback=fb,
    )
    return svc, rdb.connect(tmp_path / "r.db"), fb


def submit(
    svc: RehearsalService, conn: Any, sid: int, slide: int = 1, part: int = 1, **kw: Any
) -> Any:
    audio = kw.pop("audio", None) or SPEECH
    return svc.submit_segment(conn, sid, audio, GOOD, slide, part, 0, 500)


def test_start_snapshots_the_script_and_defaults(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert s.status == "recording"
    assert len(script_from_json(s.script_json).slides) == 4
    assert s.script_path == str(tmp_path / "roteiro.md")


def test_another_script_path_is_another_working_copy(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    svc.edit_slide(conn, sid, 1, 1, 1_000, "Outro começo.")
    other = tmp_path / "outro.md"
    other.write_text(
        FIXTURE.read_text(encoding="utf-8").replace(
            "---\n\n# Antecipação", '## S5 — Extra · ⏱ 0:10\n"Mais."\n\n---\n\n# Antecipação'
        ),
        encoding="utf-8",
    )
    svc2, _, _ = make(tmp_path, script_path=other)
    script = svc2.load_script(conn)
    assert len(script.slides) == 5
    assert script.slides[0].text.startswith("Bom dia")
    assert svc.load_script(conn).slides[0].text == "Outro começo."


def test_seed_once_then_the_file_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "r.md"
    path.write_text(FIXTURE.read_text("utf-8"), "utf-8")
    svc, conn, _ = make(tmp_path, script_path=path)
    assert svc.load_script(conn).slides[0].title == "Capa"
    path.write_text("garbage", "utf-8")
    assert svc.load_script(conn).slides[0].title == "Capa"
    path.unlink()
    assert len(svc.load_script(conn).slides) == 4
    s = rdb.get_session(conn, svc.start(conn, 250))
    assert s is not None and len(script_from_json(s.script_json).slides) == 4


def test_unparseable_seed_is_unavailable_and_not_stored(tmp_path: Path) -> None:
    path = tmp_path / "r.md"
    path.write_text("garbage", "utf-8")
    svc, conn, _ = make(tmp_path, script_path=path)
    with pytest.raises(ScriptUnavailable):
        svc.load_script(conn)
    path.write_text(FIXTURE.read_text("utf-8"), "utf-8")
    assert len(svc.load_script(conn).slides) == 4


def test_missing_seed_file_is_unavailable(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, script_path=tmp_path / "nada.md")
    with pytest.raises(ScriptUnavailable):
        svc.load_script(conn)


def test_start_stores_the_working_copy_id(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    s = rdb.get_session(conn, sid)
    assert s is not None
    script_id, script = svc.working_copy(conn)
    assert s.script_id == script_id
    assert script_from_json(s.script_json) == script


def test_edit_persists_into_the_next_session(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    r = svc.edit_slide(conn, sid, 2, 1, 61_000, '"Começo agora."')
    assert (r.text, r.word_count, r.slide_n) == ("Começo agora.", 2, 2)
    assert svc.load_script(conn).slides[1].text == "Começo agora."
    assert svc.load_script(conn).slides[1].word_count == 2
    sid2 = svc.start(conn, 250)
    s2 = rdb.get_session(conn, sid2)
    assert s2 is not None
    assert script_from_json(s2.script_json).slides[1].text == "Começo agora."
    # The first session's snapshot is untouched: before == original.
    s1 = rdb.get_session(conn, sid)
    assert s1 is not None
    assert script_from_json(s1.script_json).slides[1].text == "Começo."
    [edit] = rdb.list_edits(conn, sid)
    assert edit.id == r.edit_id
    assert (edit.part, edit.elapsed_ms) == (1, 61_000)
    assert (edit.before_text, edit.after_text) == ("Começo.", "Começo agora.")


def test_edit_rules(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    with pytest.raises(RehearsalConflict):
        svc.edit_slide(conn, sid, 9, 1, 0, "Texto.")
    with pytest.raises(RehearsalConflict):
        svc.edit_slide(conn, sid, 0, 1, 0, "Texto.")
    with pytest.raises(InvalidText, match="vazio"):
        svc.edit_slide(conn, sid, 2, 1, 0, "  \n ")
    with pytest.raises(InvalidText, match="vazio"):
        svc.edit_slide(conn, sid, 2, 1, 0, '""')
    with pytest.raises(InvalidText, match="## "):
        svc.edit_slide(conn, sid, 2, 1, 0, "Texto.\n## x")
    with pytest.raises(InvalidText):
        svc.edit_slide(conn, sid, 2, 1, 0, "Texto.\n---")
    with pytest.raises(RehearsalConflict, match="texto igual ao atual"):
        svc.edit_slide(conn, sid, 2, 1, 0, ' "Começo." ')
    assert rdb.list_edits(conn, sid) == []

    svc.edit_slide(conn, sid, 2, 1, 1_000, "Primeira.")
    svc.edit_slide(conn, sid, 2, 2, 2_000, "Segunda.")
    with pytest.raises(RehearsalConflict, match="texto igual ao atual"):
        svc.edit_slide(conn, sid, 2, 3, 3_000, "Segunda.")
    first, second = rdb.list_edits(conn, sid)
    assert (first.before_text, first.after_text) == ("Começo.", "Primeira.")
    assert (second.before_text, second.after_text) == ("Primeira.", "Segunda.")

    with pytest.raises(RehearsalNotFound):
        svc.edit_slide(conn, 999, 2, 1, 0, "Texto.")
    svc.finish(conn, sid)
    with pytest.raises(RehearsalConflict, match="não está gravando"):
        svc.edit_slide(conn, sid, 2, 1, 0, "Depois.")


def test_edit_on_a_session_without_a_working_copy_is_a_conflict(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    script = parse_script(FIXTURE.read_text("utf-8"))
    sid = rdb.create_session(
        conn, pause_threshold_ms=250, script_json=script_to_json(script), script_path=None
    )
    with pytest.raises(RehearsalConflict, match="Sessão sem roteiro vivo."):
        svc.edit_slide(conn, sid, 2, 1, 0, "Texto.")


def test_session_final_script_applies_edits_in_order() -> None:
    script = parse_script(FIXTURE.read_text("utf-8"))

    def edit(id_: int, slide_n: int, before: str, after: str) -> rdb.SlideEdit:
        return rdb.SlideEdit(id_, 1, 7, slide_n, 1, 0, before, after, "t")

    session = rdb.RehearsalSession(
        id=7,
        started_at="t",
        finished_at=None,
        status="recording",
        language="pt",
        pause_threshold_ms=250,
        script_json=script_to_json(script),
        script_path=None,
        feedback_status="none",
        feedback_json=None,
        feedback_error=None,
        feedback_model=None,
        script_id=1,
    )
    edits = [
        edit(1, 2, "Começo.", "Um."),
        edit(2, 4, "Obrigado pela atenção.", "Fim."),
        edit(3, 2, "Um.", "Dois três."),
    ]
    final: Script = session_final_script(session, edits)
    assert [s.text for s in final.slides][1] == "Dois três."
    assert final.slides[1].word_count == 2
    assert final.slides[3].text == "Fim."
    assert final.slides[0] == script.slides[0]
    assert session_final_script(session, []) == script


def test_download_renders_current_texts(tmp_path: Path) -> None:
    path = tmp_path / "r.md"
    path.write_text(FIXTURE.read_text("utf-8"), "utf-8")
    svc, conn, _ = make(tmp_path, script_path=path)
    name, md = svc.download(conn)
    assert (name, md) == ("r.md", FIXTURE.read_text("utf-8"))
    sid = svc.start(conn, 250)
    svc.edit_slide(conn, sid, 3, 1, 5_000, "Novo corpo.\n\nCom dois parágrafos.")
    path.unlink()
    name, md = svc.download(conn)
    assert name == "r.md"
    assert parse_script(md) == svc.load_script(conn)
    assert "Novo corpo." in md


def test_download_without_script_path_is_unavailable(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, use_default_script=False)
    with pytest.raises(ScriptUnavailable):
        svc.download(conn)


def test_feedback_request_uses_the_final_text(tmp_path: Path) -> None:
    svc, conn, fb = make(tmp_path)
    sid = svc.start(conn, 250)
    svc.edit_slide(conn, sid, 1, 1, 2_000, "Texto editado na pausa.")
    submit(svc, conn, sid, 1)
    svc.finish(conn, sid)
    assert fb.requests[0].slides[0].script_text == "Texto editado na pausa."


def test_start_without_script_path_raises_script_unavailable(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, use_default_script=False)
    with pytest.raises(ScriptUnavailable):
        svc.start(conn, 250)


def test_submit_segment_stores_wav_intervals_and_queues_analysis(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    tr = CountingTranscriber()
    svc, conn, _ = make(tmp_path, queue=q, transcriber=tr)
    sid = svc.start(conn, 250)
    receipt = submit(svc, conn, sid, 2)
    assert receipt.slide_n == 2 and receipt.part == 1
    assert receipt.verification.ok
    seg = rdb.get_segment(conn, receipt.segment_id)
    assert seg is not None
    assert Path(seg.wav_path).is_file() and Path(seg.raw_wav_path).is_file()
    assert seg.analysis_status == "pending"
    assert rdb.get_intervals(conn, seg.id)
    assert len(q.jobs) == 1
    q.drain()
    seg = rdb.get_segment(conn, receipt.segment_id)
    assert seg is not None
    assert seg.analysis_status == "done"
    assert seg.asr_words_json is not None and "hello" in seg.asr_words_json
    assert isinstance(json.loads(seg.nuclei_json or "null"), list)
    assert tr.calls == 1 and tr.language == "pt"


def test_parts_are_stored_as_sent(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    # Part 2 arriving first (part 1's upload was retried) must not take part 1's number.
    late = submit(svc, conn, sid, 3, part=2)
    early = submit(svc, conn, sid, 3, part=1)
    assert (late.part, early.part) == (2, 1)
    stored = {s.id: s.part for s in rdb.list_segments(conn, sid)}
    assert stored == {late.segment_id: 2, early.segment_id: 1}


def test_duplicate_part_is_a_conflict_and_writes_nothing(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    submit(svc, conn, sid, 3, part=1)
    files_before = sorted(svc.recordings_dir.iterdir())
    with pytest.raises(SegmentDuplicate, match="segmento já recebido"):
        submit(svc, conn, sid, 3, part=1)
    assert isinstance(SegmentDuplicate("x"), RehearsalConflict)
    assert len(rdb.list_segments(conn, sid)) == 1
    assert sorted(svc.recordings_dir.iterdir()) == files_before


def test_duplicate_that_races_past_the_check_is_a_conflict_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    submit(svc, conn, sid, 3, part=1)
    files_before = sorted(svc.recordings_dir.iterdir())
    monkeypatch.setattr(rdb, "segment_exists", lambda *args: False)  # the UNIQUE index decides
    with pytest.raises(SegmentDuplicate, match="segmento já recebido"):
        submit(svc, conn, sid, 3, part=1)
    assert len(rdb.list_segments(conn, sid)) == 1
    assert sorted(svc.recordings_dir.iterdir()) == files_before


def test_silent_segment_is_analysed_as_no_words(tmp_path: Path) -> None:
    tr = CountingTranscriber()
    svc, conn, _ = make(tmp_path, transcriber=tr)
    sid = svc.start(conn, 250)
    r = submit(svc, conn, sid, audio=wav_bytes(0.3, silence=True))
    seg = rdb.get_segment(conn, r.segment_id)
    assert seg is not None
    assert seg.analysis_status == "done"
    assert seg.asr_words_json == "[]"
    assert tr.calls == 0


def test_submit_after_finish_is_a_conflict(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    svc.finish(conn, sid)
    with pytest.raises(RehearsalConflict):
        submit(svc, conn, sid)


def test_submit_out_of_range_slide_is_a_conflict(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    for n in (0, 5):
        with pytest.raises(RehearsalConflict):
            submit(svc, conn, sid, n)


def test_upload_over_limit_is_rejected(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    with pytest.raises(UploadTooLarge):
        submit(svc, conn, sid, audio=bytes(MAX_UPLOAD_BYTES + 1))


def test_analysis_failure_is_recorded_not_raised(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, transcriber=RaisingTranscriber())
    sid = svc.start(conn, 250)
    r = submit(svc, conn, sid)
    seg = rdb.get_segment(conn, r.segment_id)
    assert seg is not None
    assert seg.analysis_status == "failed"
    assert seg.analysis_error is not None and "RuntimeError" in seg.analysis_error


def test_finish_queues_feedback_after_segments_and_stores_result(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    svc, conn, fb = make(tmp_path, queue=q)
    sid = svc.start(conn, 250)
    submit(svc, conn, sid, 1)
    svc.finish(conn, sid)
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert s.status == "finished" and s.feedback_status == "pending"
    assert s.feedback_model == "fake-feedback"
    assert len(q.jobs) == 2
    q.drain()
    s = rdb.get_session(conn, sid)
    assert s is not None and s.feedback_status == "done"
    assert json.loads(s.feedback_json or "{}")["overall"]["strengths"] == ["bom"]
    req = fb.requests[0]
    assert len(req.slides) == 1  # finished early: slides after the last recorded one are out
    assert req.slides[0].status == "spoken" and req.slides[0].transcript == "hello world"


def test_feedback_unavailable_is_recorded(tmp_path: Path) -> None:
    fb = FakeFeedback(FeedbackUnavailable("sem parecer"))
    svc, conn, _ = make(tmp_path, feedback=fb)
    sid = svc.start(conn, 250)
    svc.finish(conn, sid)
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert s.feedback_status == "unavailable" and s.feedback_error == "sem parecer"


def test_retry_feedback_only_from_failed_or_unavailable(tmp_path: Path) -> None:
    fb = FakeFeedback(FeedbackFailed("falhou"))
    svc, conn, _ = make(tmp_path, feedback=fb)
    sid = svc.start(conn, 250)
    svc.finish(conn, sid)
    s = rdb.get_session(conn, sid)
    assert s is not None and s.feedback_status == "failed"
    fb.error = None
    svc.retry_feedback(conn, sid)
    s = rdb.get_session(conn, sid)
    assert s is not None and s.feedback_status == "done"
    n = len(fb.requests)
    with pytest.raises(RehearsalConflict):
        svc.retry_feedback(conn, sid)
    assert len(fb.requests) == n


def test_requeue_unfinished_resubmits_pending_segments(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    svc, conn, _ = make(tmp_path, queue=q)
    sid = svc.start(conn, 250)
    submit(svc, conn, sid, 1)
    submit(svc, conn, sid, 2)
    q.jobs.clear()
    assert svc.requeue_unfinished(conn) == 2
    q.drain()
    assert rdb.unfinished_segment_ids(conn) == []


def test_segment_and_intervals_are_written_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("disk")

    monkeypatch.setattr(rdb, "insert_intervals", boom)
    with pytest.raises(RuntimeError):
        submit(svc, conn, sid)
    assert rdb.list_segments(conn, sid) == []


def test_segment_without_intervals_is_failed_not_silent(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    svc, conn, _ = make(tmp_path, queue=q)
    sid = svc.start(conn, 250)
    r = submit(svc, conn, sid)
    conn.execute("DELETE FROM rehearsal_intervals WHERE segment_id = ?", (r.segment_id,))
    q.drain()
    seg = rdb.get_segment(conn, r.segment_id)
    assert seg is not None
    assert seg.analysis_status == "failed"
    assert seg.analysis_error is not None and "no intervals" in seg.analysis_error


def test_requeue_unfinished_resubmits_pending_feedback(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    svc, conn, fb = make(tmp_path, queue=q)
    sid = svc.start(conn, 250)
    svc.finish(conn, sid)
    q.jobs.clear()
    assert svc.requeue_unfinished(conn) == 1
    q.drain()
    s = rdb.get_session(conn, sid)
    assert s is not None and s.feedback_status == "done"
    assert len(fb.requests) == 1


def test_reanalyze_a_failed_segment_queues_it_again(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    tr = FlakyTranscriber()
    svc, conn, _ = make(tmp_path, queue=q, transcriber=tr)
    sid = svc.start(conn, 250)
    r = submit(svc, conn, sid)
    q.drain()
    seg = rdb.get_segment(conn, r.segment_id)
    assert seg is not None and seg.analysis_status == "failed"
    tr.broken = False
    svc.reanalyze_segment(conn, sid, r.segment_id)
    seg = rdb.get_segment(conn, r.segment_id)
    assert seg is not None and seg.analysis_status == "pending"
    assert len(q.jobs) == 1
    q.drain()
    seg = rdb.get_segment(conn, r.segment_id)
    assert seg is not None and seg.analysis_status == "done" and seg.analysis_error is None
    assert seg.asr_words_json is not None and "hello" in seg.asr_words_json


def test_reanalyze_is_a_conflict_unless_failed(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    r = submit(svc, conn, sid)
    with pytest.raises(RehearsalConflict):
        svc.reanalyze_segment(conn, sid, r.segment_id)


def test_reanalyze_unknown_or_foreign_segment_is_not_found(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, transcriber=RaisingTranscriber())
    sid = svc.start(conn, 250)
    other = svc.start(conn, 250)
    r = submit(svc, conn, sid)
    with pytest.raises(RehearsalNotFound):
        svc.reanalyze_segment(conn, other, r.segment_id)
    with pytest.raises(RehearsalNotFound):
        svc.reanalyze_segment(conn, sid, 999)


def test_finish_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("disk")

    monkeypatch.setattr(rdb, "set_feedback", boom)
    with pytest.raises(RuntimeError):
        svc.finish(conn, sid)
    s = rdb.get_session(conn, sid)
    assert s is not None and s.status == "recording" and s.feedback_status == "none"


def test_finish_with_an_unavailable_provider_records_it_without_a_job(tmp_path: Path) -> None:
    q = ManualAnalysisQueue()
    fb = UnavailableFeedback()
    svc, conn, _ = make(tmp_path, queue=q, feedback=fb)
    sid = svc.start(conn, 250)
    svc.finish(conn, sid)
    s = rdb.get_session(conn, sid)
    assert s is not None and s.status == "finished"
    assert s.feedback_status == "unavailable"
    assert s.feedback_error == "Claude Code não está instalado."
    assert s.feedback_model == "fake-feedback"
    assert q.jobs == []
    assert fb.requests == []


def test_an_edit_of_a_slide_the_seed_lacks_is_unavailable_not_a_crash(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    script_id, _ = svc.working_copy(conn)
    sid = svc.start(conn, 250)
    rdb.insert_edit(  # e.g. orphaned by a reseed run with foreign keys off
        conn,
        script_id=script_id,
        session_id=sid,
        slide_n=99,
        part=1,
        elapsed_ms=0,
        before_text="a",
        after_text="b",
    )
    for call in (svc.working_copy, svc.load_script, svc.download):
        with pytest.raises(ScriptUnavailable, match="Roteiro vivo inconsistente: .*S99"):
            call(conn)
    with pytest.raises(ScriptUnavailable, match="Roteiro vivo inconsistente"):
        svc.start(conn, 250)


def test_edit_script_slide_outside_a_take(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    r = svc.edit_script_slide(conn, 2, ' "Começo de novo." ')
    assert (r.slide_n, r.text, r.word_count) == (2, "Começo de novo.", 3)
    assert svc.load_script(conn).slides[1].text == "Começo de novo."
    script_id, _ = svc.working_copy(conn)
    [row] = conn.execute("SELECT * FROM rehearsal_slide_edits").fetchall()
    assert (row["session_id"], row["part"], row["elapsed_ms"]) == (None, 0, 0)
    assert (row["before_text"], row["after_text"]) == ("Começo.", "Começo de novo.")
    assert row["script_id"] == script_id
    # The next take snapshots the new text and its own report has no edits.
    sid = svc.start(conn, 250)
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert script_from_json(s.script_json).slides[1].text == "Começo de novo."
    assert rdb.list_edits(conn, sid) == []
    svc.abandon(conn, sid)
    # A second review edit builds on the first.
    r2 = svc.edit_script_slide(conn, 2, "Terceira versão.")
    assert r2.edit_id > r.edit_id
    rows = conn.execute("SELECT before_text FROM rehearsal_slide_edits ORDER BY id").fetchall()
    assert [x["before_text"] for x in rows] == ["Começo.", "Começo de novo."]


def test_edit_script_slide_rules(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    with pytest.raises(RehearsalNotFound):
        svc.edit_script_slide(conn, 9, "Texto.")
    with pytest.raises(RehearsalNotFound):
        svc.edit_script_slide(conn, 0, "Texto.")
    with pytest.raises(InvalidText, match="vazio"):
        svc.edit_script_slide(conn, 2, '""')
    with pytest.raises(InvalidText, match="## "):
        svc.edit_script_slide(conn, 2, "Texto.\n## x")
    with pytest.raises(RehearsalConflict, match="texto igual ao atual"):
        svc.edit_script_slide(conn, 2, "Começo.")
    assert conn.execute("SELECT COUNT(*) FROM rehearsal_slide_edits").fetchone()[0] == 0


def test_edit_script_slide_refused_while_a_take_records(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    with pytest.raises(RehearsalConflict, match=TAKE_IN_PROGRESS):
        svc.edit_script_slide(conn, 2, "Durante.")
    svc.finish(conn, sid)
    svc.edit_script_slide(conn, 2, "Depois.")
    sid2 = svc.start(conn, 250)
    svc.abandon(conn, sid2)
    svc.edit_script_slide(conn, 2, "Depois do abandono.")
    assert svc.load_script(conn).slides[1].text == "Depois do abandono."


def test_edit_script_slide_ignores_a_stale_recording_take(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = rdb.create_session(conn, pause_threshold_ms=250, script_json="{}", script_path=None)
    conn.execute(
        "UPDATE rehearsal_sessions SET started_at = '2026-01-01T00:00:00' WHERE id = ?", (sid,)
    )
    svc.edit_script_slide(conn, 2, "Depois de uma aba morta.")
    assert svc.load_script(conn).slides[1].text == "Depois de uma aba morta."


def test_edit_script_slide_refused_by_a_fresh_recording_take(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    rdb.create_session(conn, pause_threshold_ms=250, script_json="{}", script_path=None)
    with pytest.raises(RehearsalConflict, match=TAKE_IN_PROGRESS):
        svc.edit_script_slide(conn, 2, "Durante.")


def test_edit_script_slide_without_a_script_is_unavailable(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, use_default_script=False)
    with pytest.raises(ScriptUnavailable):
        svc.edit_script_slide(conn, 2, "Texto.")
