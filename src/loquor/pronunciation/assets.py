"""Pinned model artifacts. Download is an explicit setup step, never an API side effect."""

import os
from pathlib import Path

SCORER_REPO = "Jianshu001/wavlm-phoneme-scorer"
SCORER_REVISION = "19f6b9675d02a61dcd5b2aec0fdcc4364c1fc9da"
CTC_REPO = "facebook/wav2vec2-xlsr-53-espeak-cv-ft"
CTC_REVISION = "2c733782da5604684829819a5eb744c193fe9398"
WAVLM_REPO = "microsoft/wavlm-large"
WAVLM_REVISION = "c1423ed94bb01d80a3f5ce5bc39f6026a0f4828c"
MODEL_VERSION = f"wavlm-phoneme/{SCORER_REVISION[:12]}+loquor-1"
ASSETS = (
    ("scorer", SCORER_REPO, SCORER_REVISION, ["wavlm_finetuned.pt", "README.md"]),
    ("ctc", CTC_REPO, CTC_REVISION,
     ["config.json", "preprocessor_config.json", "vocab.json", "pytorch_model.bin", "README.md"]),
    ("wavlm", WAVLM_REPO, WAVLM_REVISION,
     ["config.json", "preprocessor_config.json", "README.md"]),
)


def model_dir() -> Path:
    default = Path(__file__).resolve().parents[3] / "data" / "pronunciation-models"
    return Path(os.environ.get("LOQUOR_PRONUNCIATION_MODELS", default))


def missing_assets(root: Path) -> list[str]:
    return [f"{folder}/{name}" for folder, _, _, names in ASSETS for name in names
            if not (root / folder / name).is_file()]


FRENCH_REPO = "Cnam-LMSSC/wav2vec2-french-phonemizer"
FRENCH_REVISION = "12cd9dbad43d19ccebfe89041a7aad2df7133230"
FRENCH_MODEL_VERSION = f"cnam-french/{FRENCH_REVISION[:12]}+phone-comparison-2"
FRENCH_ASSETS = (
    ("french", FRENCH_REPO, FRENCH_REVISION,
     ["config.json", "preprocessor_config.json", "vocab.json", "model.safetensors",
      "tokenizer_config.json", "special_tokens_map.json", "added_tokens.json", "README.md"]),
)
