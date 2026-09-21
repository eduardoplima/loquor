"""ASR edge: verbatim transcription with word timestamps.

CrisperWhisper 2.0 (transformers backend). Verified on this machine (M3 Pro, 2026-08):
- device='auto' selects CPU with float16 → ~50x slowdown; we pick MPS explicitly.
- hallucination_mitigation imports ctranslate2 (Linux-only fork) → disabled.
- Word timestamps on the fixture landed within -98..+8 ms of known gap boundaries.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

MODEL_NAME = "nyralabs/CrisperWhisper2.0_turbo"


@dataclass(frozen=True)
class TranscriptWord:
    text: str
    start_ms: int
    end_ms: int


class Transcriber(Protocol):
    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]: ...


def transcribe_words(
    transcriber: Transcriber, wav_path: Path, language: str = "en"
) -> list[TranscriptWord]:
    """Call language-aware transcribers while keeping custom engines compatible."""
    try:
        return transcriber.transcribe(wav_path, language=language)
    except TypeError:
        return transcriber.transcribe(wav_path)


@lru_cache(maxsize=1)
def _model() -> Any:
    import torch
    from crisperwhisper import CrisperWhisperModel

    if torch.backends.mps.is_available():
        return CrisperWhisperModel(MODEL_NAME, device="mps")
    return CrisperWhisperModel(MODEL_NAME, device="cpu", compute_type="float32")


class CrisperWhisperTranscriber:
    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        result = _model().transcribe(
            str(wav_path),
            language=language,
            word_timestamps=True,
            hallucination_mitigation=False,
        )
        return [
            TranscriptWord(
                text=w.word.strip(),
                start_ms=round(w.start * 1000),
                end_ms=round(w.end * 1000),
            )
            for w in (result.words or [])  # None when the audio contains no speech
            if w.word.strip()
        ]
