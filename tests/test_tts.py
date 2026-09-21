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
