"""Forced alignment edge: word timings + confidence for a known word sequence.

torchaudio MMS_FA (wav2vec2 CTC). Verified on this machine (2026-08): present and
un-deprecated in torchaudio 2.11; fixture gap-boundary errors within -93..+61 ms;
per-word confidence = duration-weighted mean token posterior.
"""

import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from loquor.audio.normalize import ANALYSIS_SAMPLE_RATE
from loquor.loading import heavy_load
from loquor.modea.word_diff import normalize_word


@dataclass(frozen=True)
class AlignmentSpan:
    """Timing for one word; None fields mean the word could not be aligned."""

    start_ms: int | None
    end_ms: int | None
    confidence: float | None


class ReferenceAligner(Protocol):
    def align(self, wav_path: Path, words: list[str]) -> list[AlignmentSpan]: ...


@lru_cache(maxsize=1)
def _bundle() -> tuple[Any, dict[str, int]]:
    with heavy_load():
        import torchaudio

        bundle = torchaudio.pipelines.MMS_FA
        return bundle.get_model(with_star=False), bundle.get_dict(star=None)


class MMSAligner:
    def align(self, wav_path: Path, words: list[str]) -> list[AlignmentSpan]:
        import torch
        import torchaudio.functional as F

        model, dictionary = _bundle()

        with wave.open(str(wav_path), "rb") as w:
            if w.getframerate() != ANALYSIS_SAMPLE_RATE:
                raise ValueError(f"{wav_path} must be {ANALYSIS_SAMPLE_RATE} Hz")
            frames = w.readframes(w.getnframes())
        waveform = (
            torch.frombuffer(bytearray(frames), dtype=torch.int16).to(torch.float32) / 32768.0
        ).unsqueeze(0)

        # Only characters in the CTC dictionary are alignable; a word may lose some
        # characters (digits, accents) or all of them (then it gets no span).
        alignable = [
            [c for c in normalize_word(word) if c in dictionary] for word in words
        ]
        flat = [c for chars in alignable for c in chars]
        if not flat:
            return [AlignmentSpan(None, None, None) for _ in words]

        with torch.inference_mode():
            emission, _ = model(waveform)
        targets = torch.tensor([[dictionary[c] for c in flat]], dtype=torch.int32)
        try:
            alignments, scores = F.forced_align(emission, targets, blank=0)
        except Exception:
            return [AlignmentSpan(None, None, None) for _ in words]
        token_spans = F.merge_tokens(alignments[0], scores[0].exp())

        ms_per_frame = waveform.shape[1] * 1000 / emission.shape[1] / ANALYSIS_SAMPLE_RATE
        result: list[AlignmentSpan] = []
        cursor = 0
        for chars in alignable:
            if not chars:
                result.append(AlignmentSpan(None, None, None))
                continue
            spans = token_spans[cursor : cursor + len(chars)]
            cursor += len(chars)
            weight = sum(s.end - s.start for s in spans)
            confidence = (
                sum(s.score * (s.end - s.start) for s in spans) / weight if weight else None
            )
            result.append(
                AlignmentSpan(
                    start_ms=round(spans[0].start * ms_per_frame),
                    end_ms=round(spans[-1].end * ms_per_frame),
                    confidence=confidence,
                )
            )
        return result
