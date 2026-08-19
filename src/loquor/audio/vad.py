"""Acoustic silence detection — the source of truth for pause segmentation (trap #2).

Silero VAD, ONNX-free torch backend. Silences are emitted down to SILENCE_FLOOR_MS so
pause thresholds stay a query-time filter over stored intervals, never a re-analysis.
"""

import wave
from functools import lru_cache
from pathlib import Path
from typing import Any

import torch
from silero_vad import get_speech_timestamps, load_silero_vad

from loquor.audio.normalize import ANALYSIS_SAMPLE_RATE
from loquor.models import Interval

# Floor below which a silence is not measurable/meaningful; well under any usable
# pause threshold (default 250 ms) so history can be re-thresholded freely.
SILENCE_FLOOR_MS = 100

# Speech bursts shorter than this are VAD noise; but keep it short enough that brief
# function words don't vanish (their loss would merge two pauses into one).
MIN_SPEECH_MS = 100


@lru_cache(maxsize=1)
def _model() -> Any:
    return load_silero_vad()


def _read_analysis_wav(wav_path: Path) -> torch.Tensor:
    """Read our own normalized 16 kHz mono s16 wav; avoids the torchcodec decode stack."""
    with wave.open(str(wav_path), "rb") as w:
        if w.getframerate() != ANALYSIS_SAMPLE_RATE or w.getnchannels() != 1:
            raise ValueError(f"{wav_path} is not a normalized {ANALYSIS_SAMPLE_RATE} Hz mono wav")
        frames = w.readframes(w.getnframes())
    ints = torch.frombuffer(bytearray(frames), dtype=torch.int16)
    return ints.to(torch.float32) / 32768.0


def detect_intervals(wav_path: Path) -> list[Interval]:
    """Contiguous speech/silence intervals tiling [0, duration] of a 16 kHz mono wav."""
    audio = _read_analysis_wav(wav_path)
    total_ms = round(len(audio) * 1000 / ANALYSIS_SAMPLE_RATE)

    speeches = get_speech_timestamps(
        audio,
        _model(),
        sampling_rate=ANALYSIS_SAMPLE_RATE,
        min_silence_duration_ms=SILENCE_FLOOR_MS,
        min_speech_duration_ms=MIN_SPEECH_MS,
        speech_pad_ms=0,  # padding would silently shorten every measured pause
    )

    intervals: list[Interval] = []
    cursor = 0
    for s in speeches:
        start_ms = round(s["start"] * 1000 / ANALYSIS_SAMPLE_RATE)
        end_ms = round(s["end"] * 1000 / ANALYSIS_SAMPLE_RATE)
        if start_ms > cursor:
            intervals.append(Interval(kind="silence", start_ms=cursor, end_ms=start_ms))
        intervals.append(Interval(kind="speech", start_ms=start_ms, end_ms=end_ms))
        cursor = end_ms
    if cursor < total_ms:
        intervals.append(Interval(kind="silence", start_ms=cursor, end_ms=total_ms))
    return intervals
