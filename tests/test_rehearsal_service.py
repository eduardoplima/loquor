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
from loquor.rehearsal.script import script_from_json
from loquor.rehearsal.service import (
    MAX_UPLOAD_BYTES,
    RehearsalConflict,
    RehearsalNotFound,
    RehearsalService,
    ScriptUnavailable,
    SegmentDuplicate,
    UploadTooLarge,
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


def test_session_keeps_its_own_script_snapshot(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    path = tmp_path / "roteiro.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "---\n\n# Antecipação", '## S5 — Extra · ⏱ 0:10\n"Mais."\n\n---\n\n# Antecipação'
        ),
        encoding="utf-8",
    )
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert len(script_from_json(s.script_json).slides) == 4
    assert len(svc.load_script().slides) == 5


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
