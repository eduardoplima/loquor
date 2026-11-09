"""Game master through Claude Code's print mode, on the owner's Claude subscription login
instead of an API key: a thin adapter over `loquor.claude_cli`, which holds the stripped-down
`claude -p` recipe (no tools, no settings, no session, an empty working directory) and the
verification notes for its flags.

What Claude receives is the scenario text and the player's transcribed words, which go to
Anthropic; nothing else in loquor leaves the machine. The rules travel as the system prompt;
the transcript only ever travels on stdin, because process arguments are visible to other
local processes.

Measured with `sonnet`: about 3.5-4 s and 1,800 input tokens per reply (the Codex CLI: about
7-9 s and 15,000).
"""

import subprocess

from loquor import claude_cli
from loquor.claude_cli import CliFailed, CliUnavailable, Runner
from loquor.game.gm import GMFailed, GMReply, GMUnavailable, HistoryItem
from loquor.game.gm_prompt import REPLY_SCHEMA, parse_reply, scene_request, system_rules
from loquor.models import ScenarioSpec

TIMEOUT_SECONDS = 90
DEFAULT_MODEL = "sonnet"


class ClaudeGameMaster:
    def __init__(
        self,
        model: str | None = None,
        binary: str = claude_cli.DEFAULT_BINARY,
        runner: Runner = subprocess.run,
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self.binary = binary
        self.runner = runner
        self.name = f"claude-code:{self.model}"

    def unavailable_reason(self) -> str | None:
        return claude_cli.unavailable_reason(self.binary, self.runner)

    def reply(
        self,
        scenario: ScenarioSpec,
        history: list[HistoryItem],
        player_turns_used: int,
        max_player_turns: int,
    ) -> GMReply:
        try:
            structured = claude_cli.run_structured(
                system_prompt=system_rules(scenario),
                request=scene_request(scenario, history, player_turns_used, max_player_turns),
                schema=REPLY_SCHEMA,
                model=self.model,
                binary=self.binary,
                runner=self.runner,
                timeout=TIMEOUT_SECONDS,
                tmp_prefix="loquor-gm-",
            )
        except CliUnavailable as error:
            raise GMUnavailable(str(error)) from error
        except CliFailed as error:
            raise GMFailed(str(error)) from error
        return parse_reply(structured)
