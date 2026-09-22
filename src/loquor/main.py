"""Dev entry point: uvicorn loquor.main:app

LOQUOR_DATA_DIR  where the database and recordings live (default: ./data)
LOQUOR_GM        which game master narrates: unset for none, 'scripted' for canned lines,
                 'claude' for Claude Code on your Claude login (sends transcript text to
                 Anthropic), 'codex' for the Codex CLI on your ChatGPT login (to OpenAI)
LOQUOR_GM_MODEL  optional model for the chosen CLI (claude defaults to 'sonnet')
LOQUOR_TTS       voices: unset or 'auto' for Kokoro with eSpeak standing in until the models are
                 downloaded (scripts/download_tts_models.py), 'kokoro', or 'espeak'
LOQUOR_TTS_SPEED speech rate for Kokoro, 0.7 to 1.2 (default 1.0)
"""

import os
from pathlib import Path

from loquor.app import create_app
from loquor.game.gm import game_master_from_env
from loquor.game.tts import synthesizer_from_env

DATA_DIR = Path(
    os.environ.get("LOQUOR_DATA_DIR", Path(__file__).resolve().parents[2] / "data")
)

app = create_app(
    DATA_DIR,
    game_master=game_master_from_env(os.environ),
    synthesizer=synthesizer_from_env(os.environ),
)
