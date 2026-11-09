"""Discourse feedback on a finished rehearsal. This holds the request/response shapes and
the provider Protocol; the Claude-backed provider fills in the rest."""

import json
from dataclasses import asdict, dataclass
from typing import Literal, Protocol

from loquor.game.worker import words_from_json
from loquor.rehearsal.db import Segment
from loquor.rehearsal.script import Script


class FeedbackUnavailable(Exception):
    """No provider is configured or reachable; retrying later may work."""


class FeedbackFailed(Exception):
    """The provider ran and gave no usable answer."""


@dataclass(frozen=True)
class FeedbackSlide:
    n: int
    title: str
    target_s: int
    actual_s: float
    script_text: str
    transcript: str | None
    status: Literal["spoken", "no_speech", "skipped", "failed"]


@dataclass(frozen=True)
class FeedbackRequest:
    slides: list[FeedbackSlide]


@dataclass(frozen=True)
class FeedbackOverall:
    strengths: list[str]
    issues: list[str]
    suggestions: list[str]


@dataclass(frozen=True)
class FeedbackSlideVerdict:
    n: int
    coverage: Literal["completa", "parcial", "omitida"]
    missed_points: list[str]
    digressions: list[str]
    note: str


@dataclass(frozen=True)
class Feedback:
    overall: FeedbackOverall
    slides: list[FeedbackSlideVerdict]


class FeedbackProvider(Protocol):
    name: str

    def assess(self, request: FeedbackRequest) -> Feedback: ...


class NoFeedback:
    name = "none"

    def assess(self, request: FeedbackRequest) -> Feedback:
        raise FeedbackUnavailable("Nenhum parecer configurado.")


def feedback_to_json(f: Feedback) -> str:
    return json.dumps(asdict(f), ensure_ascii=False)


def build_feedback_request(script: Script, segments: list[Segment]) -> FeedbackRequest:
    by_slide: dict[int, list[Segment]] = {}
    for seg in segments:
        by_slide.setdefault(seg.slide_n, []).append(seg)
    slides: list[FeedbackSlide] = []
    for slide in script.slides:
        parts = by_slide.get(slide.n, [])
        if not parts:
            actual_s, transcript = 0.0, None
            status: Literal["spoken", "no_speech", "skipped", "failed"] = "skipped"
        else:
            total_ms = sum(p.duration_ms for p in parts)
            words = [
                w.text
                for p in parts
                if p.asr_words_json is not None
                for w in words_from_json(p.asr_words_json)
            ]
            actual_s, transcript = total_ms / 1000, " ".join(words)
            if any(p.analysis_status == "failed" for p in parts):
                status = "failed"
            elif total_ms < 2000 and not words:
                status = "skipped"
            elif not words and all(p.analysis_status == "done" for p in parts):
                status = "no_speech"
            else:
                status = "spoken"
        slides.append(
            FeedbackSlide(
                n=slide.n,
                title=slide.title,
                target_s=slide.target_s,
                actual_s=actual_s,
                script_text=slide.text,
                transcript=transcript,
                status=status,
            )
        )
    return FeedbackRequest(slides)
