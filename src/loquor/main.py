"""Dev entry point: uvicorn loquor.main:app

LOQUOR_DATA_DIR  where the database and recordings live (default: ./data)
LOQUOR_GM        which game master narrates: unset for none, 'scripted' for canned lines,
                 'claude' for Claude Code on your Claude login (sends transcript text to
                 Anthropic), 'codex' for the Codex CLI on your ChatGPT login (to OpenAI)
LOQUOR_GM_MODEL  optional model for the chosen CLI (claude defaults to 'sonnet')
LOQUOR_TTS       voices: unset or 'auto' for Kokoro with eSpeak standing in until the models are
                 downloaded (scripts/download_tts_models.py), 'kokoro', or 'espeak'
LOQUOR_TTS_SPEED speech rate for Kokoro, 0.7 to 1.2 (default 1.0)
LOQUOR_REHEARSAL_SCRIPT    path to the rehearsal script (markdown); unset leaves the rehearsal
                           without a script
LOQUOR_REHEARSAL_DECK      directory of the reveal.js deck, served at /rehearsal-deck
LOQUOR_REHEARSAL_FEEDBACK  'claude' (default) asks Claude Code for discourse feedback, which
                           sends the script and transcript text to Anthropic; '' disables it
LOQUOR_REHEARSAL_MODEL     model for that feedback (default 'opus')
LOQUOR_JURIX_DIR           directory of the JURIX drill content (see loquor.jurix.content);
                           unset leaves the JURIX tab without content. Its talk and pitch
                           scripts get English timed rehearsals (loquor.jurix.rehearsal), whose
                           feedback follows LOQUOR_REHEARSAL_FEEDBACK and LOQUOR_REHEARSAL_MODEL
"""

import os
from pathlib import Path

from loquor.app import create_app
from loquor.game.gm import game_master_from_env
from loquor.game.tts import synthesizer_from_env
from loquor.rehearsal.feedback import feedback_from_env
from loquor.rehearsal.profile import ENGLISH

DATA_DIR = Path(
    os.environ.get("LOQUOR_DATA_DIR", Path(__file__).resolve().parents[2] / "data")
)


def _path_from_env(name: str) -> Path | None:
    value = os.environ.get(name, "")
    return Path(value) if value else None


app = create_app(
    DATA_DIR,
    game_master=game_master_from_env(os.environ),
    synthesizer=synthesizer_from_env(os.environ),
    rehearsal_script=_path_from_env("LOQUOR_REHEARSAL_SCRIPT"),
    rehearsal_deck=_path_from_env("LOQUOR_REHEARSAL_DECK"),
    rehearsal_feedback=feedback_from_env(os.environ),
    jurix_dir=_path_from_env("LOQUOR_JURIX_DIR"),
    jurix_rehearsal_feedback=feedback_from_env(os.environ, ENGLISH),
)
