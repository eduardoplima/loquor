"""eSpeak NG: the always-available voice, and the fallback once a neural engine exists."""

import io
import shutil
import wave

import pytest

from loquor.game.tts import EspeakSynthesizer, TTSUnavailable, wav_duration_ms
from loquor.models import VoiceSlot

needs_espeak = pytest.mark.skipif(shutil.which("espeak-ng") is None, reason="needs espeak-ng")


@needs_espeak
def test_a_sentence_becomes_a_playable_wav() -> None:
    audio = EspeakSynthesizer().synthesize("We close in ten minutes.", "female_1", "en")
    with wave.open(io.BytesIO(audio)) as wav:
        assert wav.getnframes() > 0
    assert 500 < wav_duration_ms(audio) < 6000


@needs_espeak
def test_voice_slots_sound_different() -> None:
    synth = EspeakSynthesizer()
    line = "What do you need?"
    slots: tuple[VoiceSlot, ...] = ("narrator", "female_1", "female_2", "male_1", "male_2")
    rendered = {slot: synth.synthesize(line, slot, "en") for slot in slots}
    assert len(set(rendered.values())) == 5


@needs_espeak
def test_french_uses_a_french_voice() -> None:
    synth = EspeakSynthesizer()
    assert synth.voice_name("female_1", "fr").startswith("fr")
    assert wav_duration_ms(synth.synthesize("Bonjour, que désirez-vous ?", "female_1", "fr")) > 0


@needs_espeak
def test_text_starting_with_a_dash_is_not_read_as_an_option() -> None:
    audio = EspeakSynthesizer().synthesize("-v is not a flag.", "narrator", "en")
    assert wav_duration_ms(audio) > 0


def test_missing_binary_is_reported_as_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(TTSUnavailable, match="espeak-ng"):
        EspeakSynthesizer().synthesize("Hello.", "narrator", "en")


def test_blank_text_is_refused() -> None:
    with pytest.raises(ValueError):
        EspeakSynthesizer().synthesize("   ", "narrator", "en")


# --- choosing an engine --------------------------------------------------------------------


class _Engine:
    def __init__(self, engine: str, reason: str | None = None) -> None:
        self.engine, self.reason = engine, reason
        self.warmed: list[str] = []

    def unavailable_reason(self) -> str | None:
        return self.reason

    def voice_name(self, voice_slot: VoiceSlot, language: str) -> str:
        return f"{self.engine}-{voice_slot}"

    def synthesize(self, text: str, voice_slot: VoiceSlot, language: str) -> bytes:
        return self.engine.encode()

    def warm_up(self, language: str) -> None:
        self.warmed.append(language)


def test_the_fallback_uses_the_primary_engine_when_it_is_available() -> None:
    from loquor.game.tts import FallbackSynthesizer

    primary, spare = _Engine("kokoro"), _Engine("espeak-ng")
    synth = FallbackSynthesizer(primary, spare)
    assert synth.engine == "kokoro" and synth.unavailable_reason() is None
    assert synth.synthesize("Hi.", "narrator", "en") == b"kokoro"
    assert synth.voice_name("narrator", "en") == "kokoro-narrator"
    synth.warm_up("en")
    assert primary.warmed == ["en"] and spare.warmed == []


def test_the_fallback_steps_in_and_says_why() -> None:
    from loquor.game.tts import FallbackSynthesizer

    synth = FallbackSynthesizer(
        _Engine("kokoro", "Kokoro voices are not installed."), _Engine("espeak-ng"))
    assert synth.synthesize("Hi.", "narrator", "en") == b"espeak-ng"
    assert synth.engine == "espeak-ng (kokoro unavailable: Kokoro voices are not installed.)"
    assert synth.unavailable_reason() is None


def test_nothing_available_is_reported() -> None:
    from loquor.game.tts import FallbackSynthesizer

    synth = FallbackSynthesizer(
        _Engine("kokoro", "no models"), _Engine("espeak-ng", "no binary"))
    assert synth.unavailable_reason() == "no binary"


def test_the_environment_chooses_the_voices() -> None:
    from loquor.game.kokoro_tts import KokoroSynthesizer
    from loquor.game.tts import FallbackSynthesizer, synthesizer_from_env

    for env in ({}, {"LOQUOR_TTS": "auto"}):
        auto = synthesizer_from_env(env)
        assert isinstance(auto, FallbackSynthesizer)
        assert isinstance(auto.primary, KokoroSynthesizer)
        assert isinstance(auto.fallback, EspeakSynthesizer)
    assert isinstance(synthesizer_from_env({"LOQUOR_TTS": "kokoro"}), KokoroSynthesizer)
    assert isinstance(synthesizer_from_env({"LOQUOR_TTS": "espeak"}), EspeakSynthesizer)
    with pytest.raises(ValueError, match="LOQUOR_TTS"):
        synthesizer_from_env({"LOQUOR_TTS": "siri"})


def test_speech_rate_is_configurable_within_bounds() -> None:
    from loquor.game.kokoro_tts import KokoroSynthesizer
    from loquor.game.tts import synthesizer_from_env

    slow = synthesizer_from_env({"LOQUOR_TTS": "kokoro", "LOQUOR_TTS_SPEED": "0.85"})
    assert isinstance(slow, KokoroSynthesizer) and slow.speed == 0.85
    for bad in ("0.5", "1.5", "fast"):
        with pytest.raises(ValueError, match="LOQUOR_TTS_SPEED"):
            synthesizer_from_env({"LOQUOR_TTS_SPEED": bad})
