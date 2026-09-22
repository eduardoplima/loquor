"""The voice edge: text in, WAV bytes out, all on this machine.

Voices are chosen by slot (narrator, female_1, ...), never by engine voice id, so scenarios
survive a change of engine. eSpeak NG is always available here (it is already a system
dependency) and stays as the fallback once a neural engine is added.
"""

import io
import shutil
import subprocess
import wave
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from loquor.models import Language, VoiceSlot


class TTSUnavailable(Exception):
    """The engine or its models are not installed."""


class SpeechSynthesizer(Protocol):
    @property
    def engine(self) -> str:
        """The engine's name, shown on the game page and recorded with each game."""
        ...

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


class FallbackSynthesizer:
    """The preferred engine when it can run, otherwise the spare, decided per call so that
    installing the models takes effect without a restart. It falls back on *availability*
    only: a line the preferred engine fails to speak is not quietly re-voiced by the spare
    mid-scene. That error surfaces and the line's audio is retried on request."""

    def __init__(self, primary: SpeechSynthesizer, fallback: SpeechSynthesizer) -> None:
        self.primary = primary
        self.fallback = fallback

    def _live(self) -> SpeechSynthesizer:
        return self.fallback if self.primary.unavailable_reason() else self.primary

    @property
    def engine(self) -> str:
        reason = self.primary.unavailable_reason()
        if reason is None:
            return self.primary.engine
        return f"{self.fallback.engine} ({self.primary.engine} unavailable: {reason})"

    def unavailable_reason(self) -> str | None:
        return self._live().unavailable_reason()

    def voice_name(self, voice_slot: VoiceSlot, language: Language) -> str:
        return self._live().voice_name(voice_slot, language)

    def synthesize(self, text: str, voice_slot: VoiceSlot, language: Language) -> bytes:
        return self._live().synthesize(text, voice_slot, language)

    def warm_up(self, language: Language) -> None:
        warm_up = getattr(self._live(), "warm_up", None)
        if warm_up is not None:
            warm_up(language)


MIN_SPEED, MAX_SPEED = 0.7, 1.2


def synthesizer_from_env(env: Mapping[str, str]) -> SpeechSynthesizer:
    """Which voices the server starts with. Unset or 'auto': Kokoro, with eSpeak standing in
    until the models are downloaded."""
    from loquor.game.kokoro_tts import KokoroSynthesizer  # imports this module

    raw_speed = env.get("LOQUOR_TTS_SPEED", "1.0")
    try:
        speed = float(raw_speed)
    except ValueError:
        speed = float("nan")
    if not MIN_SPEED <= speed <= MAX_SPEED:
        raise ValueError(
            f"LOQUOR_TTS_SPEED={raw_speed!r} must be a number from {MIN_SPEED} to {MAX_SPEED}"
        )
    choice = env.get("LOQUOR_TTS", "auto") or "auto"
    if choice == "auto":
        return FallbackSynthesizer(KokoroSynthesizer(speed=speed), EspeakSynthesizer())
    if choice == "kokoro":
        return KokoroSynthesizer(speed=speed)
    if choice == "espeak":
        return EspeakSynthesizer()
    raise ValueError(
        f"LOQUOR_TTS={choice!r} is not a known voice engine (known: 'auto', 'kokoro', 'espeak')"
    )
