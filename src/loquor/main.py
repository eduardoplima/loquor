"""Dev entry point: uvicorn loquor.main:app

LOQUOR_DATA_DIR  where the database and recordings live (default: ./data)
LOQUOR_GM        which game master narrates: unset for none, 'scripted' for canned lines,
                 'codex' for the Codex CLI on your ChatGPT login (sends transcript text to OpenAI)
LOQUOR_GM_MODEL  optional model name passed to the Codex CLI
"""

import os
from pathlib import Path

from loquor.app import create_app
from loquor.game.gm import game_master_from_env

DATA_DIR = Path(
    os.environ.get("LOQUOR_DATA_DIR", Path(__file__).resolve().parents[2] / "data")
)

app = create_app(DATA_DIR, game_master=game_master_from_env(os.environ))
