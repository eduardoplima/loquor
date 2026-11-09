"""ASR edge: verbatim transcription with word timestamps.

CrisperWhisper 2.0 (transformers backend). Verified on this machine (M3 Pro, 2026-08):
- device='auto' selects CPU with float16 → ~50x slowdown; we pick MPS explicitly.
- hallucination_mitigation imports ctranslate2 (Linux-only fork) → disabled.
- Word timestamps on the fixture landed within -98..+8 ms of known gap boundaries.
"""

import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from loquor.loading import heavy_load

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
    """The single call site for ASR, so every pipeline passes the session language."""
    return transcriber.transcribe(wav_path, language=language)


# One model, one inference at a time: the game turn and the rehearsal worker share it.
_TRANSCRIBE_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _model() -> Any:
    import torch
    from crisperwhisper import CrisperWhisperModel

    if torch.backends.mps.is_available():
        return CrisperWhisperModel(MODEL_NAME, device="mps")
    return CrisperWhisperModel(MODEL_NAME, device="cpu", compute_type="float32")


_model_lock = threading.Lock()


def shared_model() -> Any:
    """lru_cache does not lock while it computes: two threads arriving together (the game's
    warm-up and a first turn) would each load the model. The second one waits here instead."""
    with _model_lock, heavy_load():
        return _model()


class CrisperWhisperTranscriber:
    def warm_up(self) -> None:
        """Load the model now rather than inside the first request that needs it."""
        shared_model()

    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        with _TRANSCRIBE_LOCK:
            result = shared_model().transcribe(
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
