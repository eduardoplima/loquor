"""The voice edge: text in, WAV bytes out, all on this machine.

Voices are chosen by slot (narrator, female_1, ...), never by engine voice id, so scenarios
survive a change of engine. eSpeak NG is always available here (it is already a system
dependency) and stays as the fallback once a neural engine is added.
"""

import io
import shutil
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from loquor.models import Language, VoiceSlot


class TTSUnavailable(Exception):
    """The engine or its models are not installed."""


class SpeechSynthesizer(Protocol):
    engine: str

    def unavailable_reason(self) -> str | None:
        """Why nothing can be spoken, if the engine or its models are missing."""
        ...

    def voice_name(self, voice_slot: VoiceSlot, language: Language) -> str:
        """The engine's own voice id for a slot, recorded with each spoken line."""
        ...

    def synthesize(self, text: str, voice_slot: VoiceSlot, language: Language) -> bytes:
        """One line as a complete WAV file."""
        ...


def wav_duration_ms(audio: bytes) -> int:
    with wave.open(io.BytesIO(audio)) as wav:
        frames: int = wav.getnframes()
        rate: int = wav.getframerate()
    return round(frames * 1000 / rate)


_ESPEAK_BASE: dict[Language, str] = {"en": "en-us", "fr": "fr-fr"}
_ESPEAK_NARRATOR: dict[Language, str] = {"en": "en-gb", "fr": "fr-fr"}
_ESPEAK_VARIANT: dict[VoiceSlot, str] = {
    "narrator": "",
    "female_1": "+f3",
    "female_2": "+f2",
    "male_1": "+m3",
    "male_2": "+m7",
}
ESPEAK_WORDS_PER_MINUTE = 150


_ESPEAK_MISSING = (
    "Speech needs eSpeak NG: brew install espeak-ng (macOS) or apt install espeak-ng (Linux)."
)


class EspeakSynthesizer:
    engine = "espeak-ng"

    def unavailable_reason(self) -> str | None:
        return None if shutil.which("espeak-ng") else _ESPEAK_MISSING

    def voice_name(self, voice_slot: VoiceSlot, language: Language) -> str:
        base = _ESPEAK_NARRATOR if voice_slot == "narrator" else _ESPEAK_BASE
        return base[language] + _ESPEAK_VARIANT[voice_slot]

    def synthesize(self, text: str, voice_slot: VoiceSlot, language: Language) -> bytes:
        if not text.strip():
            raise ValueError("nothing to say")
        binary = shutil.which("espeak-ng")
        if binary is None:
            raise TTSUnavailable(_ESPEAK_MISSING)
        with TemporaryDirectory(prefix="loquor-line-") as directory:
            path = Path(directory) / "line.wav"
            try:
                subprocess.run(
                    [binary, "-v", self.voice_name(voice_slot, language),
                     "-s", str(ESPEAK_WORDS_PER_MINUTE), "-w", str(path), "--", text],
                    check=True, capture_output=True, timeout=30,
                )
                return path.read_bytes()
            except (OSError, subprocess.SubprocessError) as exc:
                raise RuntimeError("eSpeak NG could not synthesise the line.") from exc
