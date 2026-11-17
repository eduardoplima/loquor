"""Local WavLM scoring head, phoneme CTC alignment, and conservative word aggregation.

The architecture/feature contract follows the pinned pretrained scorer (MIT model card).
We do not import downloaded Python. The pinned local scorer checkpoint requires
weights_only=False because it includes NumPy metadata; it must be trusted.
Unknown words and failed alignment never become zero pronunciation scores.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from threading import Lock
from typing import Any

import torch
from torch import nn

from loquor.pronunciation.assets import MODEL_VERSION, missing_assets, model_dir
from loquor.pronunciation.audio import MAX_DURATION_SECONDS as MAX_DURATION_SECONDS
from loquor.pronunciation.audio import read_normalized_wav
from loquor.pronunciation.features import extract_english_features
from loquor.pronunciation.lexicon import IPA, PHONE_IDS, targets
from loquor.pronunciation.models import (
    AssessmentResult,
    ModelsUnavailable,
    PhoneAssessment,
    WordAssessment,
)


class PhoneScorerHead(nn.Module):
    """Parameter names and shapes must match the pretrained scoring checkpoint."""

    def __init__(self) -> None:
        super().__init__()
        self.phone_emb = nn.Embedding(len(PHONE_IDS), 32)
        layers: list[nn.Module] = []
        for inp, out, dropout in [(1058, 512, .3), (512, 512, .3), (512, 256, .2)]:
            layers.extend([nn.Linear(inp, out), nn.BatchNorm1d(out), nn.GELU(),
                           nn.Dropout(dropout)])
        self.shared = nn.Sequential(*layers)
        self.score_head = nn.Sequential(nn.Linear(256, 64), nn.GELU(), nn.Linear(64, 1))
        self.pherr_head = nn.Sequential(nn.Linear(256, 64), nn.GELU(), nn.Linear(64, 1))

    def forward(self, hidden: torch.Tensor, ids: torch.Tensor, gop: torch.Tensor,
                frames: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        features = torch.cat([hidden, self.phone_emb(ids), gop[:, None], frames[:, None]], -1)
        shared = self.shared(features)
        return self.score_head(shared).flatten(), self.pherr_head(shared).flatten()


class LocalPronunciationAssessor:
    def __init__(
        self, root: Path | None = None, device: str = "cpu", *,
        extra_lexicon: Mapping[str, list[list[str]]] | None = None,
    ) -> None:
        """`extra_lexicon` supplements CMUdict (see `lexicon.targets`); callers validate its
        phones against `lexicon.PHONE_IDS` when they load it."""
        self.root = root or model_dir()
        self.device = device
        self.extra_lexicon = extra_lexicon
        self._lock = Lock()
        self._loaded = False
        self._ctc: Any = None
        self._backbone: Any = None
        self._ctc_features: Any = None
        self._backbone_features: Any = None
        self._head: Any = None
        self._vocab: dict[str, int] = {}
        self._blank = 0

    def _load(self) -> None:
        if self._loaded:
            return
        if missing_assets(self.root):
            raise ModelsUnavailable(
                "Pronunciation models are not installed. Run: "
                "uv run python scripts/download_pronunciation_models.py"
            )
        from transformers import (
            Wav2Vec2FeatureExtractor,
            Wav2Vec2ForCTC,
            WavLMConfig,
            WavLMModel,
        )

        # This is a pinned, explicitly downloaded model artifact. It contains numpy
        # metadata alongside tensors, so PyTorch's restrictive weights-only unpickler
        # cannot read it; never load an unpinned or user-supplied checkpoint.
        checkpoint = torch.load(self.root / "scorer/wavlm_finetuned.pt",
                                map_location="cpu", weights_only=False)
        state = checkpoint["model_state"]
        config = WavLMConfig.from_pretrained(self.root / "wavlm", local_files_only=True)
        config.mask_time_prob = 0.0
        backbone = WavLMModel(config)
        backbone.load_state_dict({k.removeprefix("backbone."): v for k, v in state.items()
                                  if k.startswith("backbone.")}, strict=True)
        head = PhoneScorerHead()
        head.load_state_dict({k: v for k, v in state.items() if not k.startswith("backbone.")},
                             strict=True)
        # transformers wraps PreTrainedModel.to with functools.wraps, which mypy sees as an
        # unbound callable taking `self` first; the call itself is the ordinary Module.to.
        self._backbone = backbone.to(self.device).eval()  # type: ignore[arg-type]
        self._head = head.to(self.device).eval()
        self._ctc = Wav2Vec2ForCTC.from_pretrained(self.root / "ctc", local_files_only=True)
        self._ctc.to(self.device).eval()
        self._ctc_features = Wav2Vec2FeatureExtractor.from_pretrained(
            self.root / "ctc", local_files_only=True)
        self._backbone_features = Wav2Vec2FeatureExtractor.from_pretrained(
            self.root / "wavlm", local_files_only=True)
        self._vocab = json.loads((self.root / "ctc/vocab.json").read_text())
        self._blank = self._vocab["<pad>"]
        self._loaded = True

    def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
        with self._lock, torch.inference_mode():
            return self._assess(wav_path, transcript, self.extra_lexicon)

    def assess_with_lexicon(
        self, wav_path: Path, transcript: str, extra: Mapping[str, list[list[str]]]
    ) -> AssessmentResult:
        """The same assessment with `extra` as the supplemental lexicon for this call only,
        so one shared assessor serves callers whose pronunciations must not leak into
        each other's scores."""
        with self._lock, torch.inference_mode():
            return self._assess(wav_path, transcript, extra)

    def _assess(
        self, wav_path: Path, transcript: str, extra: Mapping[str, list[list[str]]] | None
    ) -> AssessmentResult:
        words = targets(transcript, extra=extra)
        if not words or len(words) > 150:
            raise ValueError("Use a transcript containing between 1 and 150 words.")
        rows = [WordAssessment(position=i, word=w.word,
                               pronunciation_variants=[" ".join(p) for p in w.variants])
                for i, w in enumerate(words)]
        result = AssessmentResult(model_version=MODEL_VERSION, transcript=transcript, words=rows)

        def unavailable(reason: str) -> AssessmentResult:
            for row in rows:
                row.reason = reason
            return result

        audio = read_normalized_wav(wav_path)
        wav, duration = audio.samples, audio.duration
        if audio.silent:
            return unavailable("No usable audio signal.")
        unknown = [w.word for w in words if not w.variants]
        if unknown:
            return unavailable("Transcript contains unsupported dictionary words: "
                               + ", ".join(unknown) + ". Spell out numbers or correct the text.")
        self._load()
        # v1 uses the first dictionary pronunciation. Alternatives remain visible;
        # we do not silently claim all valid variants were evaluated.
        phones = [(i, p) for i, w in enumerate(words) for p in w.variants[0]]
        symbols = [next((ipa for ipa in IPA[p] if ipa in self._vocab), None) for _, p in phones]
        if any(symbol is None for symbol in symbols):
            return unavailable("A target phoneme is unsupported by the alignment model.")
        indices = [self._vocab[s] for s in symbols if s is not None]
        inputs = self._ctc_features(wav, sampling_rate=16000, return_tensors="pt")
        logits = self._ctc(inputs.input_values.to(self.device)).logits[0].cpu()
        if not torch.isfinite(logits).all():
            return unavailable("The assessment model returned invalid values.")
        emissions = logits.log_softmax(-1)
        from torchaudio.functional import forced_align, merge_tokens

        try:
            path, path_scores = forced_align(emissions[None],
                torch.tensor([indices], dtype=torch.int32), blank=self._blank)
        except RuntimeError:
            return unavailable("The transcript could not be aligned reliably to this audio.")
        spans = merge_tokens(path[0], path_scores[0].exp(), blank=self._blank)
        if len(spans) != len(phones) or [s.token for s in spans] != indices:
            return unavailable("Phoneme alignment did not preserve the expected sequence.")
        bb_inputs = self._backbone_features(wav, sampling_rate=16000, return_tensors="pt")
        hidden = self._backbone(bb_inputs.input_values.to(self.device)).last_hidden_state[0]
        try:
            features = extract_english_features(
                emissions, hidden, spans, indices, blank=self._blank)
        except ValueError:
            return unavailable("The assessment model returned invalid features or alignment spans.")
        scores, errors = self._head(
            features.pooled, torch.tensor([PHONE_IDS[p] for _, p in phones],
                                             device=self.device),
            features.gops, features.frame_counts)
        if (scores.shape != (len(phones),) or errors.shape != (len(phones),)
                or not (torch.isfinite(scores).all() and torch.isfinite(errors).all())):
            return unavailable("The assessment model returned invalid values.")
        scores, errors = scores.clamp(0, 100).cpu(), errors.sigmoid().cpu()
        gops = features.gops.cpu().tolist()
        ms_per_frame = duration * 1000 / emissions.shape[0]
        for j, ((word_index, phone), span) in enumerate(zip(phones, spans, strict=True)):
            rows[word_index].phones.append(PhoneAssessment(
                phone=phone, ipa=symbols[j] or "", start_ms=round(span.start * ms_per_frame),
                end_ms=round(span.end * ms_per_frame), score=round(float(scores[j]), 1),
                error_probability=round(float(errors[j]), 4), gop=round(gops[j], 4)))
        for row, word in zip(rows, words, strict=True):
            row.start_ms, row.end_ms = row.phones[0].start_ms, row.phones[-1].end_ms
            if word.filler:
                row.phones = []
                row.reason = "Filler: tracked as fluency, not graded for pronunciation."
            else:
                row.status = "experimental"
                row.score = round(sum(p.score for p in row.phones) / len(row.phones), 1)
        return result
