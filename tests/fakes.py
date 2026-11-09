"""Shared fake ASR/alignment engines so API tests never load real models."""

import json
import subprocess
from pathlib import Path
from typing import Any

from loquor.asr import TranscriptWord
from loquor.modea.align import AlignmentSpan
from loquor.pronunciation.models import AssessmentResult, WordAssessment
from loquor.pronunciation.words import assessment_words


class FakeTranscriber:
    def __init__(self, words: list[tuple[str, int, int]] | None = None) -> None:
        default = [("hello", 100, 400), ("world", 500, 900)]
        self.words = [TranscriptWord(t, s, e) for t, s, e in (words or default)]

    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        return self.words


class FakeAligner:
    """Echoes each word's index into a deterministic span unless given explicit spans."""

    def __init__(self, spans: list[tuple[int | None, int | None, float | None]] | None = None):
        self.spans = [AlignmentSpan(s, e, c) for s, e, c in spans] if spans else None

    def align(self, wav_path: Path, words: list[str]) -> list[AlignmentSpan]:
        if self.spans is not None:
            assert len(words) == len(self.spans)
            return self.spans
        return [AlignmentSpan(i * 100 + 5, i * 100 + 85, 0.9) for i in range(len(words))]


class FakeAnnotator:
    """Marks word 3 as a clause start and the last word as sentence-final."""

    def annotate(self, words):  # type: ignore[no-untyped-def]
        from loquor.modeb.clause_engines import ClauseAnnotation

        labels = ["0"] * len(words)
        if labels:
            labels[-1] = "."
        return ClauseAnnotation(punct_labels=labels, clause_starts=[3] if len(words) > 3 else [])


class FakePronunciationAssessor:
    def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
        return AssessmentResult(
            transcript=transcript,
            model_version="test-model",
            words=[
                WordAssessment(
                    position=i,
                    word=word,
                    status="experimental",
                    score=84.0,
                )
                for i, word in enumerate(assessment_words(transcript, "en"))
            ],
        )


class FakeGameMaster:
    """Plays back scripted replies and records what it was asked."""

    name = "fake-gm"

    def __init__(self, replies=None) -> None:  # type: ignore[no-untyped-def]
        from loquor.game.gm import GMReply, Segment

        self.replies = list(replies or [])
        self.default = GMReply((Segment("narrator", "The scene goes on."),), "ongoing")
        self.calls: list[dict[str, object]] = []
        self.fail_next: Exception | None = None

    def unavailable_reason(self) -> str | None:
        return None

    def reply(self, scenario, history, player_turns_used, max_player_turns):  # type: ignore[no-untyped-def]
        self.calls.append({
            "scenario": scenario, "history": list(history),
            "player_turns_used": player_turns_used, "max_player_turns": max_player_turns,
        })
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        return self.replies.pop(0) if self.replies else self.default


class FakeSynthesizer:
    """A tiny valid WAV per line, and a log of what was synthesised."""

    engine = "fake-tts"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.fail = False

    def unavailable_reason(self) -> str | None:
        return None

    def voice_name(self, voice_slot: str, language: str) -> str:
        return f"fake-{language}-{voice_slot}"

    def synthesize(self, text: str, voice_slot: str, language: str) -> bytes:
        import io
        import wave

        if self.fail:
            raise RuntimeError("synthesis failed")
        self.calls.append((text, voice_slot, language))
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\x00\x00" * 1600)  # 100 ms
        return buffer.getvalue()


class ManualAnalysisQueue:
    """Holds jobs until the test drains them, to observe the pending state."""

    def __init__(self) -> None:
        self.jobs: list = []  # type: ignore[type-arg]

    def submit(self, job) -> None:  # type: ignore[no-untyped-def]
        self.jobs.append(job)

    def drain(self) -> None:
        while self.jobs:
            self.jobs.pop(0)()

    def shutdown(self) -> None:
        pass


CLAUDE_GOOD = {"segments": [{"speaker": "clerk", "text": "Show me the letter?"}],
               "scene_status": "ongoing"}


def _result(**fields: Any) -> str:
    """A `claude -p --output-format json` result, successful unless fields say otherwise."""
    base = {"type": "result", "subtype": "success", "is_error": False, "api_error_status": None,
            "result": json.dumps(CLAUDE_GOOD), "structured_output": CLAUDE_GOOD}
    return json.dumps({**base, **fields})


class FakeClaude:
    """Stands in for subprocess.run and records how it was called."""

    def __init__(self, stdout: str | None = None, returncode: int = 0, stderr: str = "",
                 raises: Exception | None = None) -> None:
        self.stdout = _result() if stdout is None else stdout
        self.returncode, self.stderr, self.raises = returncode, stderr, raises
        self.calls: list[dict[str, Any]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cwd = Path(kwargs["cwd"])
        self.calls.append({"args": args, "kwargs": kwargs,
                           "cwd_listing": sorted(p.name for p in cwd.iterdir())})
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, self.stderr)
