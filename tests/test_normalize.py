"""Normalisation: any uploaded WAV becomes 16 kHz mono 16-bit PCM for analysis."""

import math
import struct
import wave
from pathlib import Path

from loquor.audio.normalize import normalize_to_analysis_wav


def _write_stereo_wav(path: Path, sample_rate: int = 44100, seconds: float = 1.5) -> None:
    n = int(sample_rate * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n):
            sample = int(20000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            frames += struct.pack("<hh", sample, sample)
        w.writeframes(bytes(frames))


def test_normalizes_to_16k_mono_16bit(tmp_path: Path) -> None:
    src = tmp_path / "raw.wav"
    _write_stereo_wav(src)
    out = tmp_path / "norm.wav"

    result = normalize_to_analysis_wav(src, out)

    with wave.open(str(out), "rb") as w:
        assert w.getframerate() == 16000
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
    assert result.sample_rate == 16000
    assert abs(result.duration_ms - 1500) <= 5


def test_duration_reported_from_output(tmp_path: Path) -> None:
    src = tmp_path / "raw.wav"
    _write_stereo_wav(src, sample_rate=48000, seconds=0.75)
    out = tmp_path / "norm.wav"

    result = normalize_to_analysis_wav(src, out)

    assert abs(result.duration_ms - 750) <= 5
