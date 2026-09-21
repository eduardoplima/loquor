"""Read the normalized local WAV contract used by pronunciation assessors."""

import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

MAX_DURATION_SECONDS = 30


@dataclass(frozen=True)
class NormalizedAudio:
    samples: NDArray[np.float32]
    duration: float
    silent: bool


def read_normalized_wav(path: Path) -> NormalizedAudio:
    """Validate PCM16 mono 16 kHz, inclusive duration bounds and complete frames.

    The existing RMS cutoff is a signal-presence check, not a quality score.
    No resampling, trimming, or amplitude normalization is performed.
    """
    with wave.open(str(path), "rb") as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
            raise ValueError("Assessment requires normalized 16 kHz mono PCM16 WAV audio.")
        frames = audio.getnframes()
        duration = frames / 16000
        if not .25 <= duration <= MAX_DURATION_SECONDS:
            raise ValueError(f"This prototype supports recordings from 0.25 to "
                             f"{MAX_DURATION_SECONDS} seconds.")
        data = audio.readframes(frames)
        if len(data) != frames * 2:
            raise ValueError("Assessment audio contains truncated PCM frames.")
    samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / np.float32(32768)
    silent = float(np.sqrt(np.mean(samples ** 2))) < .0001
    return NormalizedAudio(samples, duration, silent)
