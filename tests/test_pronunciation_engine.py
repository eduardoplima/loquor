"""Exercise production orchestration with controlled local model outputs."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import torch
from test_pronunciation_audio import write_wav

from loquor.pronunciation import engine
from loquor.pronunciation.lexicon import PHONE_IDS

Controlled = tuple[engine.LocalPronunciationAssessor, Path, list[SimpleNamespace]]


@pytest.fixture
def controlled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Controlled:
    assessor = engine.LocalPronunciationAssessor(tmp_path)
    assessor._loaded = True
    assessor._vocab = {"<pad>": 0, "æ": 1, "ə": 2, "x": 3}
    words = [SimpleNamespace(word="at", variants=[["ae"]], filler=False),
             SimpleNamespace(word="uh", variants=[["ah"]], filler=True)]
    monkeypatch.setattr(engine, "targets", lambda _, extra=None: words)
    extractor = Mock(return_value=SimpleNamespace(input_values=torch.ones(1, 4000)))
    assessor._ctc_features = assessor._backbone_features = extractor
    logits = torch.tensor([[[20., 4., 2., 1.], [20., 0., 3., 1.],
                            [20., 5., 2., 1.], [20., 1., 4., 2.]]])
    hidden = torch.arange(12, dtype=torch.float32).reshape(1, 6, 2)
    assessor._ctc = Mock(return_value=SimpleNamespace(logits=logits))
    assessor._backbone = Mock(return_value=SimpleNamespace(last_hidden_state=hidden))
    assessor._head = Mock(return_value=(torch.tensor([80., 20.]), torch.zeros(2)))
    spans = [SimpleNamespace(start=0, end=2, token=1),
             SimpleNamespace(start=2, end=4, token=2)]
    monkeypatch.setattr("torchaudio.functional.forced_align", Mock(return_value=(
        torch.tensor([[1, 1, 2, 2]]), torch.zeros(1, 4))))
    monkeypatch.setattr("torchaudio.functional.merge_tokens", lambda *a, **kw: spans)
    return assessor, write_wav(tmp_path / "audio.wav"), spans


def test_production_uses_pure_features_and_never_grades_fillers(
    controlled: Controlled, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from loquor.pronunciation.features import extract_english_features

    assessor, path, _ = controlled
    extract = Mock(wraps=extract_english_features)
    monkeypatch.setattr(engine, "extract_english_features", extract)
    result = assessor.assess(path, "at uh")
    extract.assert_called_once()
    pooled, ids, gops, frames = assessor._head.call_args.args
    torch.testing.assert_close(pooled, torch.tensor([[2., 3.], [8., 9.]]))
    assert ids.tolist() == [PHONE_IDS["ae"], PHONE_IDS["ah"]]
    torch.testing.assert_close(gops, torch.tensor([-.5, -.5]))
    assert frames.tolist() == [2., 2.]
    assert result.words[0].score == 80
    assert result.words[0].phones[0].gop == -.5
    assert result.words[1].score is None
    assert result.words[1].phones == []
    assert result.words[1].reason is not None
    assert "Filler" in result.words[1].reason


@pytest.mark.parametrize("field", ["scores", "errors", "logits", "hidden", "spans", "shape"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_invalid_model_or_alignment_output_is_unassessed(
    controlled: Controlled, field: str, value: float,
) -> None:
    assessor, path, spans = controlled
    if field == "scores":
        assessor._head.return_value[0][0] = value
    elif field == "errors":
        assessor._head.return_value[1][0] = value
    elif field == "logits":
        assessor._ctc.return_value.logits[0, 0, 0] = value
    elif field == "hidden":
        assessor._backbone.return_value.last_hidden_state[0, 0, 0] = value
    elif field == "shape":
        assessor._head.return_value = (torch.ones(1), torch.ones(1))
    else:
        spans[0].end = 0
    result = assessor.assess(path, "at uh")
    assert all(w.score is None and not w.phones and w.reason for w in result.words)
    if field in {"logits", "hidden", "spans"}:
        assessor._head.assert_not_called()


def test_supplemental_lexicon_lets_an_unknown_word_reach_the_aligner(tmp_path: Path) -> None:
    path = write_wav(tmp_path / "audio.wav")
    plain = engine.LocalPronunciationAssessor(tmp_path)
    plain._loaded = True
    result = plain.assess(path, "zorblat")
    assert result.words[0].reason is not None
    assert "unsupported dictionary words: zorblat" in result.words[0].reason

    # `tr` is a scorer phone with no symbol in the pinned CTC vocab: the clip is refused
    # by the alignment check, not by the dictionary check.
    supplemented = engine.LocalPronunciationAssessor(
        tmp_path, extra_lexicon={"zorblat": [["z", "ao", "tr"]]})
    supplemented._loaded = True
    supplemented._vocab = {"<pad>": 0, "z": 1, "ɔː": 2}
    result = supplemented.assess(path, "zorblat")
    assert result.words[0].pronunciation_variants == ["z ao tr"]
    assert result.words[0].reason == "A target phoneme is unsupported by the alignment model."


def test_assess_with_lexicon_applies_the_lexicon_to_that_call_only(tmp_path: Path) -> None:
    path = write_wav(tmp_path / "audio.wav")
    assessor = engine.LocalPronunciationAssessor(tmp_path)
    assessor._loaded = True
    assessor._vocab = {"<pad>": 0, "z": 1, "ɔː": 2}
    extra = {"zorblat": [["z", "ao", "tr"]]}
    pinned = assessor.assess_with_lexicon(path, "zorblat", extra)
    assert pinned.words[0].pronunciation_variants == ["z ao tr"]
    plain = assessor.assess(path, "zorblat")
    assert plain.words[0].pronunciation_variants == []
