"""Pure tensor features for the pinned English scoring head (not calibration)."""

from collections.abc import Sequence
from dataclasses import dataclass
from numbers import Integral
from typing import Protocol

import torch


class PhoneSpan(Protocol):
    start: int
    end: int
    token: int


@dataclass(frozen=True)
class EnglishFeatures:
    pooled: torch.Tensor
    gops: torch.Tensor
    frame_counts: torch.Tensor


def extract_english_features(
    emissions: torch.Tensor, hidden: torch.Tensor, spans: Sequence[PhoneSpan],
    indices: Sequence[int], *, blank: int,
) -> EnglishFeatures:
    """Mean-pool scaled hidden spans, with GOP and raw CTC-frame duration.

    GOP is mean target log probability minus mean per-frame best competitor
    log probability, excluding both blank and target. Preserve the pretrained
    contract: do not negate GOP or convert frame counts to seconds.
    """
    if (emissions.ndim != 2 or hidden.ndim != 2 or not all(emissions.shape)
            or not all(hidden.shape) or emissions.shape[1] < 3):
        raise ValueError("Expected nonempty frame/feature matrices and a competing phone.")
    if not (torch.isfinite(emissions).all() and torch.isfinite(hidden).all()):
        raise ValueError("Feature inputs must be finite.")
    if not spans or len(spans) != len(indices) or not 0 <= blank < emissions.shape[1]:
        raise ValueError("Invalid alignment sequence or blank index.")
    previous_end = 0
    for span, expected in zip(spans, indices, strict=True):
        if (not isinstance(span.start, Integral) or not isinstance(span.end, Integral)
                or not previous_end <= span.start < span.end <= emissions.shape[0]
                or not 0 <= expected < emissions.shape[1] or expected == blank
                or span.token != expected):
            raise ValueError("Invalid phoneme alignment span or target index.")
        previous_end = span.end
    scale = hidden.shape[0] / emissions.shape[0]
    pooled, gops, frames = [], [], []
    for span, expected in zip(spans, indices, strict=True):
        start = int(span.start * scale)
        end = min(hidden.shape[0], max(start + 1, int(span.end * scale)))
        pooled.append(hidden[start:end].mean(0))
        segment = emissions[span.start:span.end]
        mask = torch.ones(emissions.shape[1], dtype=torch.bool, device=emissions.device)
        mask[blank] = mask[expected] = False
        gops.append(segment[:, expected].mean() - segment[:, mask].max(-1).values.mean())
        frames.append(span.end - span.start)
    return EnglishFeatures(
        torch.stack(pooled), torch.stack(gops).to(device=hidden.device, dtype=torch.float32),
        torch.tensor(frames, device=hidden.device, dtype=torch.float32),
    )
