"""French comparison semantics and offline inference contract, without model downloads."""

import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import torch

from loquor.pronunciation.french import (
    FrenchPronunciationAssessor,
    compare_words,
    ipa_phones,
    reference_phones,
)
from loquor.pronunciation.models import ModelsUnavailable, WordAssessment

FIXTURE = Path(__file__).parent / "fixtures" / "speech_gaps.wav"


def rows(*phones: str) -> list[WordAssessment]:
    return [WordAssessment(position=i, word=f"word{i}", expected_phones=ipa_phones(p))
            for i, p in enumerate(phones)]


def test_nasal_vowels_and_stress() -> None:
    assert ipa_phones("bɔ̃ʒˈuːʁ") == ["b", "ɔ̃", "ʒ", "u", "ʁ"]
    assert ipa_phones("g a | a") == ["ɡ", "a", "a"]


def test_repeated_words_and_insertions() -> None:
    words = rows("bɔ̃ʒuʁ", "bɔ̃ʒuʁ")
    compare_words(words, ipa_phones("bɔ̃ʒuʁ bɔ̃ʒuʁs"))
    assert [w.score for w in words] == [100, 80]
    assert words[1].heard_phones[-1] == "s"


def test_substitution_and_deletion() -> None:
    words = rows("bɔ̃ʒuʁ", "ami")
    compare_words(words, ipa_phones("bɔ̃ʃuʁ am"))
    assert [w.score for w in words] == [80, 66.7]


@pytest.mark.parametrize("heard", ["", "xyzxyzxyz"])
def test_unreliable_recognition_is_not_zero(heard: str) -> None:
    words = rows("bɔ̃ʒuʁ")
    compare_words(words, ipa_phones(heard))
    assert words[0].score is None
    assert words[0].status == "not_assessed"


def test_missing_whole_word_is_unassessed() -> None:
    words = rows("bɔ̃ʒuʁ", "ami")
    compare_words(words, ipa_phones("bɔ̃ʒuʁ"))
    assert words[1].score is None


def test_missing_assets_does_not_attempt_download(tmp_path: Path) -> None:
    with pytest.raises(ModelsUnavailable, match="--language fr"):
        FrenchPronunciationAssessor(tmp_path)._load()


def test_missing_espeak(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("loquor.pronunciation.french.shutil.which", lambda _: None)
    with pytest.raises(ModelsUnavailable, match="eSpeak NG"):
        reference_phones("bonjour")


def test_assessment_metadata_and_filler(monkeypatch: pytest.MonkeyPatch) -> None:
    references = {"bonjour": ipa_phones("bɔ̃ʒuʁ"), "euh": ["ø"]}
    monkeypatch.setattr("loquor.pronunciation.french.reference_phones", references.__getitem__)
    assessor = FrenchPronunciationAssessor()
    monkeypatch.setattr(assessor, "_recognize", lambda _: "bɔ̃ʒuʁ ø")
    result = assessor.assess(FIXTURE, "Bonjour [euh]")
    assert result.target_accent == "fr-FR"
    assert result.score_kind == "phoneme_similarity"
    assert result.words[0].score == 100
    assert result.words[0].phones == []  # no fabricated probabilities or times
    assert result.words[1].score is None
    assert result.recognized_ipa == "bɔ̃ʒuʁ ø"


def test_silence_without_loading_model(tmp_path: Path) -> None:
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(32000))
    result = FrenchPronunciationAssessor(tmp_path).assess(path, "Bonjour")
    assert result.words[0].score is None
    assert result.words[0].reason == "No usable audio signal."


def test_numbers_remain_unassessed() -> None:
    result = FrenchPronunciationAssessor().assess(FIXTURE, "J’ai 23 ans")
    assert len(result.words) == 3
    assert all(w.score is None for w in result.words)


def test_processor_inference_contract() -> None:
    assessor = FrenchPronunciationAssessor()
    inputs = Mock()
    inputs.to.return_value = {"input_values": torch.zeros(1, 16000)}
    processor = Mock(return_value=inputs)
    processor.batch_decode.return_value = ["bɔ̃ʒuʁ"]
    model = Mock(return_value=SimpleNamespace(logits=torch.zeros(1, 10, 60)))
    assessor._processor, assessor._model = processor, model
    assert assessor._recognize(np.zeros(16000, dtype=np.float32)) == "bɔ̃ʒuʁ"
    assert processor.call_args.kwargs["sampling_rate"] == 16000
    assert model.call_args.kwargs["input_values"].shape == (1, 16000)


def test_loader_uses_only_local_safetensors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from loquor.pronunciation.assets import FRENCH_ASSETS

    for folder, _, _, names in FRENCH_ASSETS:
        (tmp_path / folder).mkdir(exist_ok=True)
        for name in names:
            (tmp_path / folder / name).touch()
    processor = Mock()
    model = Mock()
    monkeypatch.setattr("transformers.Wav2Vec2Processor.from_pretrained", processor)
    monkeypatch.setattr("transformers.Wav2Vec2ForCTC.from_pretrained", model)
    assessor = FrenchPronunciationAssessor(tmp_path)
    assessor._load()
    assessor._load()
    processor.assert_called_once_with(tmp_path / "french", local_files_only=True)
    model.assert_called_once_with(tmp_path / "french", local_files_only=True, use_safetensors=True)


@pytest.mark.parametrize("transcript", [
    "m'entendez", "m’entendez", "m' entendez", "m ’ entendez", "m- entendez",
])
def test_elision_is_assessed_as_one_word(
    transcript: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference = Mock(return_value=ipa_phones("mɑ̃tɑ̃de"))
    monkeypatch.setattr("loquor.pronunciation.french.reference_phones", reference)
    assessor = FrenchPronunciationAssessor()
    monkeypatch.setattr(assessor, "_recognize", lambda _: "mɑ̃tɑ̃de")
    result = assessor.assess(FIXTURE, transcript)
    assert len(result.words) == 1
    assert result.words[0].word.replace("’", "'") == "m'entendez"
    assert result.words[0].score == 100
    reference.assert_called_once_with("m'entendez")


def test_repeated_elision_keeps_initial_fragment_unscored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference = Mock(return_value=ipa_phones("mɑ̃tɑ̃de"))
    monkeypatch.setattr("loquor.pronunciation.french.reference_phones", reference)
    assessor = FrenchPronunciationAssessor()
    monkeypatch.setattr(assessor, "_recognize", lambda _: "m mɑ̃tɑ̃de")
    result = assessor.assess(FIXTURE, "m- m- entendez ?")
    assert [w.word for w in result.words] == ["m-", "m'entendez"]
    assert result.words[0].score is None
    assert result.words[1].score == 100
    reference.assert_called_once_with("m'entendez")


def test_elision_does_not_merge_separate_words() -> None:
    from loquor.pronunciation.french import french_words

    assert french_words("vous me entendez est-ce l’été") == [
        "vous", "me", "entendez", "est-ce", "l’été",
    ]
