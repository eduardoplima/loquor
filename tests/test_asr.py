"""transcribe_words passes the session language through and hides nothing."""

from pathlib import Path

import pytest

from loquor.asr import TranscriptWord, transcribe_words


class RecordingTranscriber:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        self.calls.append(language)
        return [TranscriptWord("bonjour", 0, 400)]


class BrokenTranscriber:
    def __init__(self) -> None:
        self.calls = 0

    def transcribe(self, wav_path: Path, language: str = "en") -> list[TranscriptWord]:
        self.calls += 1
        raise TypeError("engine bug: unsupported operand")


def test_language_reaches_the_transcriber() -> None:
    transcriber = RecordingTranscriber()
    transcribe_words(transcriber, Path("x.wav"), "fr")
    assert transcriber.calls == ["fr"]


def test_a_type_error_inside_the_engine_is_not_retried_without_the_language() -> None:
    transcriber = BrokenTranscriber()
    with pytest.raises(TypeError, match="engine bug"):
        transcribe_words(transcriber, Path("x.wav"), "fr")
    assert transcriber.calls == 1
