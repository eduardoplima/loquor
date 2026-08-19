import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

ANALYSIS_SAMPLE_RATE = 16000


@dataclass(frozen=True)
class NormalizedAudio:
    path: Path
    sample_rate: int
    duration_ms: int


def normalize_to_analysis_wav(src: Path, dst: Path) -> NormalizedAudio:
    """Convert any audio file to 16 kHz mono 16-bit PCM WAV via ffmpeg."""
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src),
            "-ac",
            "1",
            "-ar",
            str(ANALYSIS_SAMPLE_RATE),
            "-sample_fmt",
            "s16",
            str(dst),
        ],
        check=True,
        capture_output=True,
    )
    with wave.open(str(dst), "rb") as w:
        duration_ms = round(w.getnframes() * 1000 / w.getframerate())
    return NormalizedAudio(path=dst, sample_rate=ANALYSIS_SAMPLE_RATE, duration_ms=duration_ms)
