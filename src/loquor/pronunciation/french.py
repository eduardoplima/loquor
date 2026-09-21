"""Local CNAM IPA recognition and uncalibrated, edit-distance word comparison.

CNAM is not a scoring head. Similarity is a heuristic over recognized phones;
no error probabilities, GOP values or phoneme timestamps are fabricated.
"""

import shutil
import subprocess
import unicodedata
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
import torch

from loquor.pronunciation.assets import FRENCH_ASSETS, FRENCH_MODEL_VERSION, model_dir
from loquor.pronunciation.audio import read_normalized_wav
from loquor.pronunciation.models import AssessmentResult, ModelsUnavailable, WordAssessment
from loquor.pronunciation.words import french_words

CAVEAT = (
    "Comparaison expérimentale des phonèmes reconnus par CNAM avec une référence eSpeak NG. "
    "La similarité (0–100) est calculée par distance d’édition, pas par un modèle de notation. "
    "Les erreurs de reconnaissance peuvent réduire la similarité. Les références sont générées "
    "mot par mot : liaisons, schwas facultatifs et variantes régionales ne sont pas évalués "
    "complètement. Aucun score de fluidité, de niveau ou de TOEFL."
)


def ipa_phones(text: str) -> list[str]:
    """Keep nasal vowels as one phone; ignore stress, length and word separators."""
    phones: list[str] = []
    for char in unicodedata.normalize("NFD", text.replace("g", "ɡ")):
        if char.isspace() or char in "ˈˌːˑ|_\u200d\u0361":
            continue
        if unicodedata.combining(char) and phones:
            phones[-1] += char
        else:
            phones.append(char)
    return phones



def reference_phones(word: str) -> list[str]:
    binary = shutil.which("espeak-ng")
    if binary is None:
        raise ModelsUnavailable("French assessment requires eSpeak NG. Install: brew install "
                                "espeak-ng (macOS) or apt install espeak-ng (Linux).")
    try:
        output = subprocess.run(
            [binary, "-q", "--ipa=3", "-v", "fr", "--", word],
            check=True, capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("French reference phonemization failed in eSpeak NG.") from exc
    return ipa_phones(output.stdout)


def compare_words(rows: list[WordAssessment], heard: list[str]) -> None:
    """Globally align phones, preserving word occurrences; insertions cost an edit."""
    expected = [(i, p) for i, row in enumerate(rows) for p in row.expected_phones]
    n, m = len(expected), len(heard)
    if not n or not m:
        for row in rows:
            row.reason = "No usable phoneme sequence."
        return
    # Bounded by the transcript/audio limits; avoid pathological model output.
    if n > 2000 or m > 2000:
        raise ValueError("The phoneme sequence is too long for this prototype.")
    costs = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        costs[i][0] = i
    for j in range(m + 1):
        costs[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            costs[i][j] = min(
                costs[i - 1][j - 1] + (expected[i - 1][1] != heard[j - 1]),
                costs[i - 1][j] + 1, costs[i][j - 1] + 1,
            )
    if costs[n][m] / max(n, m) > .5:
        for row in rows:
            row.reason = "The recognized phones differ too much for a reliable word comparison."
        return
    errors = [0] * len(rows)
    i, j = n, m
    while i or j:
        owner = expected[max(i - 1, 0)][0]
        if i and j and costs[i][j] == (
            costs[i - 1][j - 1] + (expected[i - 1][1] != heard[j - 1])
        ):
            rows[owner].heard_phones.append(heard[j - 1])
            errors[owner] += expected[i - 1][1] != heard[j - 1]
            i, j = i - 1, j - 1
        elif i and costs[i][j] == costs[i - 1][j] + 1:
            errors[owner] += 1
            i -= 1
        else:
            rows[owner].heard_phones.append(heard[j - 1])
            errors[owner] += 1
            j -= 1
    for row, error in zip(rows, errors, strict=True):
        row.heard_phones.reverse()
        if row.reason:  # Fillers are aligned but never scored.
            continue
        if not row.heard_phones:
            row.reason = "No recognized phones aligned to this word."
            continue
        row.status = "experimental"
        row.score = round(100 * max(0, 1 - error / len(row.expected_phones)), 1)


class FrenchPronunciationAssessor:
    def __init__(self, root: Path | None = None, device: str = "cpu") -> None:
        self.root = root or model_dir()
        self.device = device
        self._lock = Lock()
        self._model: Any = None
        self._processor: Any = None

    def _load(self) -> None:
        if self._model is not None:
            return
        if any(not (self.root / folder / name).is_file()
               for folder, _, _, names in FRENCH_ASSETS for name in names):
            raise ModelsUnavailable("French pronunciation model is not installed. Run: "
                                    "uv run python scripts/download_pronunciation_models.py "
                                    "--language fr")
        from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

        try:
            processor = Wav2Vec2Processor.from_pretrained(
                self.root / "french", local_files_only=True)
            model: Any = Wav2Vec2ForCTC.from_pretrained(
                self.root / "french", local_files_only=True, use_safetensors=True)
        except (OSError, ValueError) as exc:
            raise ModelsUnavailable(
                "French model files could not be loaded. Re-run "
                "scripts/download_pronunciation_models.py --language fr"
            ) from exc
        self._processor = processor
        self._model = model.to(self.device).eval()

    def _recognize(self, samples: np.ndarray[Any, Any]) -> str:
        self._load()
        inputs = self._processor(samples, sampling_rate=16000, return_tensors="pt")
        logits = self._model(**inputs.to(self.device)).logits
        if not torch.isfinite(logits).all():
            raise RuntimeError("The French phonemizer returned invalid values.")
        return str(self._processor.batch_decode(logits.argmax(-1).cpu())[0])

    def assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
        with self._lock, torch.inference_mode():
            return self._assess(wav_path, transcript)

    def _assess(self, wav_path: Path, transcript: str) -> AssessmentResult:
        words = french_words(transcript)
        if not 1 <= len(words) <= 150 or len(transcript) > 5000:
            raise ValueError("Use a transcript containing 1–150 words and at most 5000 characters.")
        rows = [WordAssessment(position=i, word=w) for i, w in enumerate(words)]
        result = AssessmentResult(model_version=FRENCH_MODEL_VERSION, target_accent="fr-FR",
                                  score_kind="phoneme_similarity", transcript=transcript,
                                  words=rows, caveat=CAVEAT)
        audio = read_normalized_wav(wav_path)
        wav = audio.samples
        if audio.silent:
            for row in rows:
                row.reason = "No usable audio signal."
            return result
        # Never silently delete unsupported transcript tokens and shift later words.
        if any(any(c.isdigit() for c in w) or "_" in w for w in words):
            for row in rows:
                row.reason = "Spell out numbers and remove unsupported transcript symbols."
            return result
        for row in rows:
            normalized = row.word.strip("[]").replace("’", "'").lower()
            if normalized in {"c-", "d-", "j-", "l-", "m-", "n-", "s-", "t-", "qu-"}:
                row.expected_phones = [{"c": "s", "j": "ʒ", "qu": "k"}.get(
                    normalized[:-1], normalized[:-1])]
                row.reason = "Incomplete elision: aligned as a fragment, not scored."
            else:
                row.expected_phones = reference_phones(normalized)
            row.pronunciation_variants = [" ".join(row.expected_phones)]
            if normalized in {"euh", "heu", "hum", "hm", "um", "uh"}:
                row.reason = "Filler: tracked as fluency, not graded for pronunciation."
        if any(not r.expected_phones for r in rows):
            for row in rows:
                row.reason = "A word could not be phonemized."
            return result
        result.recognized_ipa = self._recognize(wav)
        if "[UNK]" in result.recognized_ipa:
            for row in rows:
                row.reason = "The model recognized unsupported phoneme tokens."
            return result
        compare_words(rows, ipa_phones(result.recognized_ipa))
        return result
