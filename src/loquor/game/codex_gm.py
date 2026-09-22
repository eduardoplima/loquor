"""Game master through the Codex CLI, using the owner's ChatGPT login instead of an API key.

`codex exec` is a coding agent, so it is boxed in: it runs in an empty temporary directory
with the read-only sandbox and without the user's own Codex config or rules. It never sees
this project or any recording. What it does receive is the scenario text and the player's
transcribed words, which go to OpenAI; nothing else in loquor leaves the machine.

Flags verified against codex-cli 0.153.4 (`codex exec --help`): --ephemeral,
--skip-git-repo-check, --ignore-user-config, --ignore-rules, -s read-only, -C, --color,
--output-schema, -o, -m, and `-` to read the prompt from stdin. Measured on this machine:
about 7 s and 15k tokens per reply (the agent's own prompt dominates both).
"""

import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from loquor.game.gm import GMFailed, GMReply, GMUnavailable, HistoryItem
from loquor.game.gm_prompt import REPLY_SCHEMA, build_prompt, parse_reply
from loquor.models import ScenarioSpec

TIMEOUT_SECONDS = 90
_TRY_LATER = re.compile(
    r"log ?in|logged|auth|credential|usage limit|rate limit|quota|network|connect|timed? ?out"
    r"|stream error|\b5\d\d\b",
    re.IGNORECASE,
)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class CodexGameMaster:
    def __init__(
        self, model: str | None = None, binary: str = "codex", runner: Runner = subprocess.run
    ) -> None:
        self.model = model
        self.binary = binary
        self.runner = runner
        self.name = f"codex-cli:{model}" if model else "codex-cli"

    def unavailable_reason(self) -> str | None:
        if shutil.which(self.binary) is None:
            return "The Codex CLI is not installed (brew install codex)."
        try:
            status = self.runner(
                [self.binary, "login", "status"], capture_output=True, text=True, timeout=10
            )
        except (OSError, subprocess.SubprocessError):
            return "The Codex CLI did not answer."
        said = (status.stdout + status.stderr).lower()
        if status.returncode != 0 or "not logged in" in said or "logged in" not in said:
            return "The Codex CLI is not signed in. Run: codex login"
        return None

    def reply(
        self,
        scenario: ScenarioSpec,
        history: list[HistoryItem],
        player_turns_used: int,
        max_player_turns: int,
    ) -> GMReply:
        prompt = build_prompt(scenario, history, player_turns_used, max_player_turns)
        with TemporaryDirectory(prefix="loquor-gm-") as directory:
            root = Path(directory)
            workdir = root / "empty"  # all a coding agent gets to look at
            workdir.mkdir()
            schema_path, output_path = root / "schema.json", root / "reply.json"
            schema_path.write_text(json.dumps(REPLY_SCHEMA))
            args = [
                self.binary, "exec", "--ephemeral", "--skip-git-repo-check",
                "--ignore-user-config", "--ignore-rules", "-s", "read-only",
                "-C", str(workdir), "--color", "never",
                "--output-schema", str(schema_path), "-o", str(output_path),
            ]
            if self.model:
                args += ["-m", self.model]
            args.append("-")  # the prompt arrives on stdin, never as an argument
            try:
                done = self.runner(
                    args, input=prompt, capture_output=True, text=True, timeout=TIMEOUT_SECONDS
                )
            except FileNotFoundError as error:
                raise GMUnavailable("The Codex CLI is not installed.") from error
            except subprocess.TimeoutExpired as error:
                raise GMUnavailable("The game master took too long to answer.") from error
            if done.returncode != 0:
                # stderr can echo the prompt, and the prompt holds the transcript: classify
                # it, never pass it on.
                if _TRY_LATER.search(done.stderr or ""):
                    raise GMUnavailable("The Codex CLI could not reach the model. Try again.")
                raise GMFailed(f"The Codex CLI exited with status {done.returncode}.")
            if not output_path.exists():
                raise GMFailed("The Codex CLI returned no reply.")
            raw = output_path.read_text()
        return parse_reply(raw)
