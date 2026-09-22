"""Pinned voice model files. Downloading them is an explicit setup step
(scripts/download_tts_models.py), never a side effect of playing."""

import os
from pathlib import Path

REPO = "hexgrad/Kokoro-82M"
REVISION = "f3ff3571791e39611d31c381e3a41a3af07b4987"  # Apache-2.0
CONFIG = "config.json"
WEIGHTS = "kokoro-v1_0.pth"
# Exactly the voices the game uses, listed from the hub. Keep in step with kokoro_tts.VOICES;
# a test checks it.
VOICE_NAMES = ("bm_george", "af_heart", "bf_emma", "am_michael", "bm_fable", "ff_siwis")
ASSETS = (CONFIG, WEIGHTS, *(f"voices/{name}.pt" for name in VOICE_NAMES))
DOWNLOAD_HINT = "Run: uv run python scripts/download_tts_models.py"


def model_dir() -> Path:
    default = Path(__file__).resolve().parents[3] / "data" / "tts-models"
    return Path(os.environ.get("LOQUOR_TTS_MODELS", default))


def missing_assets(root: Path) -> list[str]:
    return [name for name in ASSETS if not (root / name).is_file()]
