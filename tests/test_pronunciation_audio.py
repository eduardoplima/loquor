"""Normalized local WAV contract shared by both assessors."""
import wave
from pathlib import Path

import numpy as np
import pytest


def write_wav(
    path: Path, frames: int = 4000, rate: int = 16000, channels: int = 1,
    width: int = 2, value: int = 1000,
) -> Path:
    with wave.open(str(path), "wb") as wav:
        wav.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        wav.writeframes(np.full(frames * channels, value, dtype="<i2").tobytes()
                        if width == 2 else bytes(frames * channels * width))
    return path


@pytest.mark.parametrize("frames", [4000, 480000])
def test_duration_boundaries_and_pcm_normalization(tmp_path: Path, frames: int) -> None:
    from loquor.pronunciation.audio import read_normalized_wav

    audio = read_normalized_wav(write_wav(tmp_path / "audio.wav", frames, value=-32768))
    assert audio.duration == frames / 16000
    assert audio.samples.dtype == np.float32
    np.testing.assert_array_equal(audio.samples, np.full(frames, -1, dtype=np.float32))
    assert not audio.silent


@pytest.mark.parametrize("frames", [0, 3999, 480001])
def test_duration_outside_bounds(tmp_path: Path, frames: int) -> None:
    from loquor.pronunciation.audio import read_normalized_wav

    with pytest.raises(ValueError, match="0.25 to 30 seconds"):
        read_normalized_wav(write_wav(tmp_path / "audio.wav", frames))


@pytest.mark.parametrize("kwargs", [{"rate": 8000}, {"channels": 2}, {"width": 1}])
def test_rejects_non_normalized_format(tmp_path: Path, kwargs: dict[str, int]) -> None:
    from loquor.pronunciation.audio import read_normalized_wav

    with pytest.raises(ValueError, match="16 kHz mono PCM16"):
        read_normalized_wav(write_wav(tmp_path / "audio.wav", **kwargs))


@pytest.mark.parametrize(("value", "silent"), [(0, True), (3, True), (4, False)])
def test_preserves_existing_silence_cutoff(tmp_path: Path, value: int, silent: bool) -> None:
    from loquor.pronunciation.audio import read_normalized_wav

    assert read_normalized_wav(write_wav(tmp_path / "audio.wav", value=value)).silent is silent


@pytest.mark.parametrize("language", ["engine", "french"])
def test_assessors_reject_truncated_wav_before_loading(tmp_path: Path, language: str) -> None:
    from loquor.pronunciation.engine import LocalPronunciationAssessor
    from loquor.pronunciation.french import FrenchPronunciationAssessor

    path = write_wav(tmp_path / "audio.wav")
    path.write_bytes(path.read_bytes()[:-2])
    cls = LocalPronunciationAssessor if language == "engine" else FrenchPronunciationAssessor
    with pytest.raises(ValueError, match="truncated"):
        cls(tmp_path).assess(path, "hello" if language == "engine" else "bonjour")


@pytest.mark.parametrize("language", ["engine", "french"])
def test_silence_is_unassessed_without_models(tmp_path: Path, language: str) -> None:
    from loquor.pronunciation.engine import LocalPronunciationAssessor
    from loquor.pronunciation.french import FrenchPronunciationAssessor

    cls = LocalPronunciationAssessor if language == "engine" else FrenchPronunciationAssessor
    result = cls(tmp_path).assess(write_wav(tmp_path / "audio.wav", value=0), "hello")
    assert result.words[0].score is None
    assert result.words[0].reason == "No usable audio signal."
