"""Assemble the rehearsal report from stored segments, intervals and words."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from loquor.game.worker import words_from_json
from loquor.models import Interval
from loquor.rehearsal.db import (
    AnalysisStatus,
    FeedbackStatus,
    RehearsalSession,
    Segment,
    SessionStatus,
    SlideEdit,
)
from loquor.rehearsal.metrics import (
    CheckpointRow,
    SlideMetrics,
    SlidePart,
    Totals,
    checkpoint_rows,
    slide_metrics,
    totals,
)
from loquor.rehearsal.profile import PORTUGUESE, RehearsalProfile
from loquor.rehearsal.script import only_slide, script_from_json
from loquor.rehearsal.service import session_scope_script

# A slide with no segment at all has nothing to analyse: "none", not "done".
SlideStatus = AnalysisStatus | Literal["none"]


@dataclass(frozen=True)
class SegmentRef:
    id: int
    part: int
    analysis_status: AnalysisStatus
    duration_ms: int


@dataclass(frozen=True)
class EditRef:
    id: int
    part: int
    elapsed_ms: int
    created_at: str


@dataclass(frozen=True)
class SlideReport:
    metrics: SlideMetrics
    title: str
    transcript: str | None
    analysis_status: SlideStatus
    timeline: list[Interval]  # all parts concatenated, offset by earlier parts' durations
    segments: list[SegmentRef]
    text_before: str  # the slide as it stood when the take began
    text_after: str  # the slide as it stood at the end, after this take's edits
    edited: bool
    edits: list[EditRef]


@dataclass(frozen=True)
class RehearsalReport:
    session_id: int
    started_at: str
    finished_at: str | None
    status: SessionStatus
    threshold_ms: int
    analysis_pending: int
    slides: list[SlideReport]
    slides_edited: int
    checkpoints: list[CheckpointRow]
    totals: Totals
    feedback_status: FeedbackStatus
    feedback: dict[str, Any] | None
    feedback_error: str | None
    feedback_model: str | None
    # A single-slide take: `slides`, `totals` and the feedback cover this slide alone.
    slide_n: int | None = None


def _slide_status(segs: list[Segment]) -> AnalysisStatus:
    for status in ("failed", "running", "pending"):
        if any(s.analysis_status == status for s in segs):
            return status
    return "done"


def build_report(
    session: RehearsalSession,
    segments: list[Segment],
    intervals_of: Callable[[int], list[Interval]],
    threshold_ms: int,
    edits: Sequence[SlideEdit] = (),
    profile: RehearsalProfile = PORTUGUESE,
) -> RehearsalReport:
    before = {s.n: s.text for s in script_from_json(session.script_json).slides}
    script = session_scope_script(session, list(edits))
    ordered_edits = sorted(edits, key=lambda e: e.id)
    slide_reports: list[SlideReport] = []
    all_words: list[str] = []
    for slide in script.slides:
        segs = sorted((s for s in segments if s.slide_n == slide.n), key=lambda s: s.part)
        parts: list[SlidePart] = []
        timeline: list[Interval] = []
        texts: list[str] = []
        offset = 0
        for seg in segs:
            intervals = intervals_of(seg.id)
            done = seg.analysis_status == "done"
            words = words_from_json(seg.asr_words_json) if done and seg.asr_words_json else []
            nuclei = json.loads(seg.nuclei_json) if done and seg.nuclei_json else []
            parts.append(SlidePart(seg.duration_ms, intervals, words, nuclei, done))
            timeline += [
                Interval(i.kind, i.start_ms + offset, i.end_ms + offset) for i in intervals
            ]
            offset += seg.duration_ms
            texts += [w.text for w in words]
        slide_edits = [e for e in ordered_edits if e.slide_n == slide.n]
        metrics = slide_metrics(slide, parts, threshold_ms)
        if metrics.analysed:
            all_words += texts
        slide_reports.append(
            SlideReport(
                metrics=metrics,
                title=slide.title,
                transcript=" ".join(texts) if metrics.analysed else None,
                analysis_status=_slide_status(segs) if segs else "none",
                timeline=timeline,
                segments=[SegmentRef(s.id, s.part, s.analysis_status, s.duration_ms) for s in segs],
                text_before=before[slide.n],
                text_after=slide.text,
                edited=bool(slide_edits),
                edits=[EditRef(e.id, e.part, e.elapsed_ms, e.created_at) for e in slide_edits],
            )
        )
    metrics_list = [s.metrics for s in slide_reports]
    return RehearsalReport(
        session_id=session.id,
        started_at=session.started_at,
        finished_at=session.finished_at,
        status=session.status,
        threshold_ms=threshold_ms,
        analysis_pending=sum(1 for s in segments if s.analysis_status in ("pending", "running")),
        slides=slide_reports,
        slides_edited=sum(1 for s in slide_reports if s.edited),
        checkpoints=checkpoint_rows(script, metrics_list),
        totals=totals(
            script,
            metrics_list,
            threshold_ms,
            all_words,
            crutch_words=profile.crutch_words,
            crutch_caveat=profile.crutch_caveat,
        ),
        feedback_status=session.feedback_status,
        feedback=json.loads(session.feedback_json) if session.feedback_json else None,
        feedback_error=session.feedback_error,
        feedback_model=session.feedback_model,
        slide_n=session.slide_n,
    )


def report_json(report: RehearsalReport) -> dict[str, Any]:
    return asdict(report)


def session_summary(session: RehearsalSession, segments: list[Segment]) -> dict[str, Any]:
    script = script_from_json(session.script_json)
    if session.slide_n is not None:
        script = only_slide(script, session.slide_n)
    return {
        "id": session.id,
        "started_at": session.started_at,
        "finished_at": session.finished_at,
        "status": session.status,
        "total_actual_s": sum(s.duration_ms for s in segments) / 1000,
        "total_target_s": script.total_target_s,
        "slides_recorded": len({s.slide_n for s in segments}),
        "slide_n": session.slide_n,
    }
