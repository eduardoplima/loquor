"""Kokoro voices. The model is faked here; one test at the end uses the real one if present."""

import io
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from loquor.game.kokoro_tts import VOICES, KokoroSynthesizer
from loquor.game.tts_assets import ASSETS, missing_assets, model_dir
from loquor.models import VoiceSlot

SLOTS: tuple[VoiceSlot, ...] = ("narrator", "female_1", "female_2", "male_1", "male_2")


class Chunk:
    def __init__(self, audio: np.ndarray) -> None:
        self.audio = audio


class FakePipelines:
    """Stands in for the pipeline factory: records what was built and what was said."""

    def __init__(self, samples: np.ndarray | None = None, build_seconds: float = 0.0) -> None:
        self.samples = samples if samples is not None else np.full(2400, 0.25, dtype=np.float32)
        self.build_seconds = build_seconds
        self.built: list[str] = []
        self.said: list[dict[str, Any]] = []

    def __call__(self, lang_code: str):  # type: ignore[no-untyped-def]
        time.sleep(self.build_seconds)
        self.built.append(lang_code)

        def pipeline(text: str, voice: str, speed: float):  # type: ignore[no-untyped-def]
            self.said.append({"lang": lang_code, "text": text, "voice": voice, "speed": speed})
            yield Chunk(self.samples)

        return pipeline


@pytest.fixture
def installed(tmp_path: Path) -> Path:
    """A model directory with every pinned file present (empty files are enough here)."""
    for name in ASSETS:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return tmp_path


def _wav(audio: bytes) -> tuple[int, int, int, np.ndarray]:
    with wave.open(io.BytesIO(audio)) as wav:
        frames = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
        return wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), frames


# --- voices --------------------------------------------------------------------------------


def test_english_slots_have_five_distinct_voices_on_the_matching_pipeline() -> None:
    chosen = [VOICES["en"][slot] for slot in SLOTS]
    assert len({voice for _, voice in chosen}) == 5
    for lang_code, voice in chosen:
        assert voice[0] == lang_code  # a British voice goes through the British pipeline
    assert VOICES["en"]["narrator"] == ("b", "bm_george")


def test_french_has_one_voice_for_every_slot() -> None:
    assert {VOICES["fr"][slot] for slot in SLOTS} == {("f", "ff_siwis")}


def test_every_voice_in_the_table_is_a_pinned_asset() -> None:
    voices = {voice for table in VOICES.values() for _, voice in table.values()}
    assert {f"voices/{voice}.pt" for voice in voices} <= set(ASSETS)
    assert {"config.json", "kokoro-v1_0.pth"} <= set(ASSETS)


def test_voice_name_is_the_kokoro_voice_id(installed: Path) -> None:
    synth = KokoroSynthesizer(root=installed, pipeline_factory=FakePipelines())
    assert synth.voice_name("female_1", "en") == "af_heart"
    assert synth.voice_name("male_2", "fr") == "ff_siwis"


# --- synthesis -----------------------------------------------------------------------------


def test_a_line_becomes_a_24khz_mono_pcm16_wav(installed: Path) -> None:
    pipelines = FakePipelines()
    synth = KokoroSynthesizer(root=installed, pipeline_factory=pipelines)
    rate, channels, width, frames = _wav(synth.synthesize("We close soon.", "female_1", "en"))
    assert (rate, channels, width) == (24000, 1, 2)
    assert len(frames) == 2400 and frames[0] == round(0.25 * 32767)
    said = pipelines.said[0]
    assert (said["lang"], said["text"], said["speed"]) == ("a", "We close soon.", 1.0)
    assert said["voice"] == str(installed / "voices" / "af_heart.pt")  # a local file, no hub


def test_loud_samples_are_clipped_not_wrapped(installed: Path) -> None:
    loud = np.array([1.7, -1.7, 0.5], dtype=np.float32)
    synth = KokoroSynthesizer(root=installed, pipeline_factory=FakePipelines(loud))
    *_, frames = _wav(synth.synthesize("Loud.", "narrator", "en"))
    assert list(frames) == [32767, -32767, round(0.5 * 32767)]


def test_torch_style_tensors_are_accepted(installed: Path) -> None:
    import torch

    tensor = torch.full((1200,), 0.1)
    synth = KokoroSynthesizer(root=installed, pipeline_factory=FakePipelines(tensor))  # type: ignore[arg-type]
    *_, frames = _wav(synth.synthesize("Hi.", "narrator", "en"))
    assert len(frames) == 1200


def test_french_is_synthesised_sentence_by_sentence(installed: Path) -> None:
    # Kokoro does not chunk espeak-based languages and may truncate a long text.
    pipelines = FakePipelines()
    synth = KokoroSynthesizer(root=installed, pipeline_factory=pipelines)
    line = "La pluie frappe le toit. Que désirez-vous ? Dépêchez-vous !"
    *_, frames = _wav(synth.synthesize(line, "female_1", "fr"))
    assert [s["text"] for s in pipelines.said] == [
        "La pluie frappe le toit.", "Que désirez-vous ?", "Dépêchez-vous !"]
    assert len(frames) == 3 * 2400
    english = FakePipelines()
    KokoroSynthesizer(root=installed, pipeline_factory=english).synthesize(
        "One. Two. Three.", "narrator", "en")
    assert len(english.said) == 1  # the English pipeline chunks for itself


def test_speed_is_passed_through(installed: Path) -> None:
    pipelines = FakePipelines()
    KokoroSynthesizer(root=installed, speed=0.85, pipeline_factory=pipelines).synthesize(
        "Slowly.", "narrator", "en")
    assert pipelines.said[0]["speed"] == 0.85


def test_blank_text_is_refused(installed: Path) -> None:
    with pytest.raises(ValueError):
        KokoroSynthesizer(root=installed, pipeline_factory=FakePipelines()).synthesize(
            "  ", "narrator", "en")


# --- loading -------------------------------------------------------------------------------


def test_each_pipeline_is_built_once_and_only_when_needed(installed: Path) -> None:
    pipelines = FakePipelines()
    synth = KokoroSynthesizer(root=installed, pipeline_factory=pipelines)
    assert pipelines.built == []
    for _ in range(2):
        synth.synthesize("Hello.", "female_1", "en")  # American
        synth.synthesize("Hello.", "narrator", "en")  # British
    assert pipelines.built == ["a", "b"]


def test_concurrent_first_calls_build_one_pipeline(installed: Path) -> None:
    pipelines = FakePipelines(build_seconds=0.05)
    synth = KokoroSynthesizer(root=installed, pipeline_factory=pipelines)
    threads = [threading.Thread(target=synth.synthesize, args=("Hi.", "female_1", "en"))
               for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert pipelines.built == ["a"]


def test_warm_up_builds_the_pipelines_for_a_language(installed: Path) -> None:
    pipelines = FakePipelines()
    KokoroSynthesizer(root=installed, pipeline_factory=pipelines).warm_up("en")
    assert sorted(pipelines.built) == ["a", "b"]
    assert pipelines.said == []


# --- availability --------------------------------------------------------------------------


def test_missing_models_name_the_download_script_and_nothing_is_built(tmp_path: Path) -> None:
    pipelines = FakePipelines()
    synth = KokoroSynthesizer(root=tmp_path, pipeline_factory=pipelines)
    reason = synth.unavailable_reason()
    assert reason is not None and "scripts/download_tts_models.py" in reason
    from loquor.game.tts import TTSUnavailable

    with pytest.raises(TTSUnavailable):
        synth.synthesize("Hello.", "narrator", "en")
    assert pipelines.built == []  # no model, and so no fetch, was ever attempted
    assert "kokoro-v1_0.pth" in missing_assets(tmp_path)


def test_installed_models_are_available(installed: Path) -> None:
    assert KokoroSynthesizer(root=installed, pipeline_factory=FakePipelines()
                             ).unavailable_reason() is None


def test_an_overlong_espeak_data_path_is_reported_before_it_crashes(installed: Path) -> None:
    synth = KokoroSynthesizer(root=installed, pipeline_factory=FakePipelines(),
                              espeak_data_path=lambda: "/x" * 90)
    reason = synth.unavailable_reason()
    assert reason is not None and "path" in reason and "180" in reason


def test_the_model_directory_can_be_moved(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOQUOR_TTS_MODELS", str(tmp_path))
    assert model_dir() == tmp_path
    monkeypatch.delenv("LOQUOR_TTS_MODELS")
    assert model_dir().parts[-2:] == ("data", "tts-models")


# --- the real model, when it has been downloaded -------------------------------------------


@pytest.mark.skipif(bool(missing_assets(model_dir())), reason="Kokoro models not downloaded")
def test_the_real_model_speaks_english_and_french_from_local_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")  # any attempt to fetch now fails loudly
    synth = KokoroSynthesizer()
    for text, slot, language in (
        ("We close in ten minutes. What do you need?", "female_1", "en"),
        ("Bonjour. Que puis-je faire pour vous ?", "narrator", "fr"),
    ):
        rate, _, _, frames = _wav(synth.synthesize(text, slot, language))  # type: ignore[arg-type]
        seconds = len(frames) / rate
        assert 1.0 < seconds < 8.0
        assert np.abs(frames).mean() > 100  # speech, not silence
