"""Synthetic parity tests: no weights, downloads, or audio inference."""
from types import SimpleNamespace

import pytest
import torch


def inputs() -> tuple[torch.Tensor, torch.Tensor, list[SimpleNamespace]]:
    emissions = torch.tensor([[20., 4., 2., 1.], [20., 0., 3., 1.],
                              [20., 5., 2., 1.], [20., 1., 4., 2.]]).log_softmax(-1)
    hidden = torch.arange(12, dtype=torch.float32).reshape(6, 2)
    spans = [SimpleNamespace(start=0, end=2, token=1),
             SimpleNamespace(start=2, end=4, token=2)]
    return emissions, hidden, spans


def test_feature_contract_target_minus_best_nonblank_competitor_and_raw_frames() -> None:
    from loquor.pronunciation.features import extract_english_features

    emissions, hidden, spans = inputs()
    originals = emissions.clone(), hidden.clone()
    features = extract_english_features(emissions, hidden, spans, [1, 2], blank=0)
    torch.testing.assert_close(features.pooled, torch.tensor([[2., 3.], [8., 9.]]))
    torch.testing.assert_close(features.gops, torch.tensor([-.5, -.5]))
    torch.testing.assert_close(features.frame_counts, torch.tensor([2., 2.]))
    torch.testing.assert_close(emissions, originals[0])
    torch.testing.assert_close(hidden, originals[1])


def test_short_span_retains_one_hidden_frame() -> None:
    from loquor.pronunciation.features import extract_english_features

    emissions, hidden, _ = inputs()
    features = extract_english_features(emissions, hidden[:2],
        [SimpleNamespace(start=1, end=2, token=1)], [1], blank=0)
    torch.testing.assert_close(features.pooled, hidden[:1])
    assert features.frame_counts.tolist() == [1.]


@pytest.mark.parametrize(("start", "end"), [(-1, 2), (1, 1), (2, 1), (0, 5), (.5, 2)])
def test_rejects_invalid_spans(start: int | float, end: int) -> None:
    from loquor.pronunciation.features import extract_english_features

    emissions, hidden, _ = inputs()
    with pytest.raises(ValueError):
        extract_english_features(emissions, hidden,
            [SimpleNamespace(start=start, end=end, token=1)], [1], blank=0)


@pytest.mark.parametrize("case", ["empty", "count", "token", "overlap", "blank", "id",
                                  "no_competitor", "empty_hidden", "rank"])
def test_rejects_invalid_feature_contract(case: str) -> None:
    from loquor.pronunciation.features import extract_english_features

    emissions, hidden, spans = inputs()
    ids, blank = [1, 2], 0
    if case == "empty":
        spans, ids = [], []
    elif case == "count":
        ids = [1]
    elif case == "token":
        ids = [2, 1]
    elif case == "overlap":
        spans[1].start = 1
    elif case == "blank":
        blank = 1
    elif case == "id":
        ids[0] = 8
    elif case == "no_competitor":
        emissions, spans, ids = emissions[:, :2], spans[:1], [1]
    elif case == "empty_hidden":
        hidden = hidden[:0]
    else:
        hidden = hidden[None]
    with pytest.raises(ValueError):
        extract_english_features(emissions, hidden, spans, ids, blank=blank)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.parametrize("field", ["emissions", "hidden"])
def test_rejects_nonfinite_input(field: str, value: float) -> None:
    from loquor.pronunciation.features import extract_english_features

    emissions, hidden, spans = inputs()
    (emissions if field == "emissions" else hidden)[0, 0] = value
    with pytest.raises(ValueError, match="finite"):
        extract_english_features(emissions, hidden, spans, [1, 2], blank=0)
