"""Discourse feedback on a finished rehearsal: one `claude -p` call compares, slide by
slide, what was planned (the script) with what was said (the ASR transcript) and returns a
structured verdict. Only text leaves the machine, on stdin, through the shared stripped-down
recipe in `loquor.claude_cli`."""

import json
import subprocess
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ValidationError

from loquor import claude_cli
from loquor.claude_cli import CliFailed, CliUnavailable, Runner
from loquor.game.worker import words_from_json
from loquor.rehearsal.db import Segment
from loquor.rehearsal.profile import PORTUGUESE, RehearsalProfile
from loquor.rehearsal.script import Script


class FeedbackUnavailable(Exception):
    """No provider is configured or reachable; retrying later may work."""


class FeedbackFailed(Exception):
    """The provider ran and gave no usable answer."""


SlideFeedbackStatus = Literal["spoken", "no_speech", "skipped", "failed", "unrecorded"]


@dataclass(frozen=True)
class FeedbackSlide:
    n: int
    title: str
    target_s: int
    actual_s: float
    script_text: str
    transcript: str | None
    status: SlideFeedbackStatus
    edited: bool = False


@dataclass(frozen=True)
class FeedbackRequest:
    slides: list[FeedbackSlide]


@dataclass(frozen=True)
class FeedbackOverall:
    strengths: list[str]
    issues: list[str]
    suggestions: list[str]


Coverage = Literal["completa", "parcial", "omitida"]

DEFAULT_MODEL = "opus"
TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class FeedbackSlideVerdict:
    n: int
    coverage: Coverage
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

    def __init__(self, profile: RehearsalProfile = PORTUGUESE) -> None:
        self.profile = profile

    def assess(self, request: FeedbackRequest) -> Feedback:
        raise FeedbackUnavailable(self.profile.feedback.not_configured)


def feedback_to_json(f: Feedback) -> str:
    return json.dumps(asdict(f), ensure_ascii=False)


def build_feedback_request(
    script: Script,
    segments: list[Segment],
    edited_slides: set[int] | frozenset[int] = frozenset(),
) -> FeedbackRequest:
    """Every slide up to the last one recorded. Slides after it were never reached (the take
    ended early) and are left out; a slide before it with no segment lost its upload and is
    marked unrecorded, never skipped."""
    by_slide: dict[int, list[Segment]] = {}
    for seg in segments:
        by_slide.setdefault(seg.slide_n, []).append(seg)
    last_recorded = max(by_slide, default=0)
    slides: list[FeedbackSlide] = []
    for slide in script.slides:
        if slide.n > last_recorded:
            break
        parts = by_slide.get(slide.n, [])
        status: SlideFeedbackStatus
        if not parts:
            actual_s, transcript = 0.0, None
            status = "unrecorded"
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
                edited=slide.n in edited_slides,
            )
        )
    return FeedbackRequest(slides)


class _OverallModel(BaseModel):
    model_config = {"extra": "forbid"}
    strengths: list[str]
    issues: list[str]
    suggestions: list[str]


class _SlideModel(BaseModel):
    model_config = {"extra": "forbid"}
    n: int
    coverage: Coverage
    missed_points: list[str]
    digressions: list[str]
    note: str


class _FeedbackModel(BaseModel):
    model_config = {"extra": "forbid"}
    overall: _OverallModel
    slides: list[_SlideModel]


_STRINGS: dict[str, Any] = {"type": "array", "items": {"type": "string"}}

# Written by hand, like the game master's: every object closed, every property required.
FEEDBACK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["overall", "slides"],
    "properties": {
        "overall": {
            "type": "object",
            "additionalProperties": False,
            "required": ["strengths", "issues", "suggestions"],
            "properties": {
                "strengths": _STRINGS,
                "issues": _STRINGS,
                "suggestions": {**_STRINGS, "maxItems": 3},
            },
        },
        "slides": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["n", "coverage", "missed_points", "digressions", "note"],
                "properties": {
                    "n": {"type": "integer"},
                    "coverage": {"type": "string", "enum": ["completa", "parcial", "omitida"]},
                    "missed_points": _STRINGS,
                    "digressions": _STRINGS,
                    "note": {"type": "string"},
                },
            },
        },
    },
}


def system_prompt(profile: RehearsalProfile = PORTUGUESE) -> str:
    """The coach's standing instructions, in the profile's language. Fixed."""
    return profile.feedback.system_prompt


def _data(text: str) -> str:
    """Script and transcript go in as data: angle brackets cannot open or close a tag."""
    return text.replace("<", "‹").replace(">", "›")


def _clock(seconds: float) -> str:
    total = int(seconds + 0.5)  # nearest second, halves up
    return f"{total // 60}:{total % 60:02d}"


def feedback_request_text(
    request: FeedbackRequest, profile: RehearsalProfile = PORTUGUESE
) -> str:
    """The user message: every slide's plan, timing and transcript, in order."""
    text = profile.feedback
    blocks = []
    for slide in request.slides:
        said = text.status_text.get(slide.status) or _data(slide.transcript or "")
        label = text.edited_script_label if slide.edited else text.script_label
        blocks.append(
            f"S{slide.n} — {_data(slide.title)} "
            f"({text.planned} {_clock(slide.target_s)}, {text.spoken} {_clock(slide.actual_s)})\n"
            f"{label}:\n{_data(slide.script_text)}\n"
            f"{text.transcript_label}:\n{said}"
        )
    return "\n\n".join(blocks)


def parse_feedback(raw: dict[str, Any], profile: RehearsalProfile = PORTUGUESE) -> Feedback:
    """Check the structured reply against the verdict shape. The schema already constrains
    it; this is the net under that. Slide numbers are not checked against the request."""
    try:
        parsed = _FeedbackModel.model_validate(raw)
    except ValidationError as error:
        raise FeedbackFailed(profile.feedback.unexpected_format) from error
    o = parsed.overall
    return Feedback(
        FeedbackOverall(list(o.strengths), list(o.issues), list(o.suggestions)),
        [
            FeedbackSlideVerdict(
                s.n, s.coverage, list(s.missed_points), list(s.digressions), s.note
            )
            for s in parsed.slides
        ],
    )


# The report shows the provider's errors to the owner, in the rehearsal's language. The shared
# CLI recipe speaks English; its stable messages are matched by value (the profile's
# `cli_messages`), anything else gets a generic line.


class ClaudeFeedback:
    """Feedback from Claude Code's print mode on the owner's subscription login."""

    def __init__(
        self,
        model: str | None = None,
        binary: str = claude_cli.DEFAULT_BINARY,
        runner: Runner = subprocess.run,
        profile: RehearsalProfile = PORTUGUESE,
    ) -> None:
        self.profile = profile
        self.model = model or DEFAULT_MODEL
        self.binary = binary
        self.runner = runner
        self.name = f"claude-code:{self.model}"

    def unavailable_reason(self) -> str | None:
        reason = claude_cli.unavailable_reason(self.binary, self.runner)
        return None if reason is None else self._cli_message(reason)

    def _cli_message(self, reason: str) -> str:
        text = self.profile.feedback
        return text.cli_messages.get(reason, text.cli_unavailable)

    def assess(self, request: FeedbackRequest) -> Feedback:
        try:
            result = claude_cli.run_structured(
                system_prompt=system_prompt(self.profile),
                request=feedback_request_text(request, self.profile),
                schema=FEEDBACK_SCHEMA,
                model=self.model,
                binary=self.binary,
                runner=self.runner,
                timeout=TIMEOUT_SECONDS,
                tmp_prefix="loquor-rehearsal-",
            )
        except CliUnavailable as error:
            raise FeedbackUnavailable(self._cli_message(str(error))) from error
        except CliFailed as error:
            raise FeedbackFailed(self.profile.feedback.failed) from error
        return parse_feedback(result, self.profile)


def feedback_from_env(
    env: Mapping[str, str], profile: RehearsalProfile = PORTUGUESE
) -> FeedbackProvider:
    """LOQUOR_REHEARSAL_FEEDBACK: unset or "claude" uses Claude Code (model from
    LOQUOR_REHEARSAL_MODEL, default opus); empty turns feedback off. The same switch covers
    every profile: one hosted dependency, one off switch."""
    choice = env.get("LOQUOR_REHEARSAL_FEEDBACK", "claude")
    if choice == "claude":
        return ClaudeFeedback(model=env.get("LOQUOR_REHEARSAL_MODEL") or None, profile=profile)
    if choice == "":
        return NoFeedback(profile)
    raise ValueError(f"LOQUOR_REHEARSAL_FEEDBACK must be 'claude' or empty, not {choice!r}.")
