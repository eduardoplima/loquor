"""Game master through Claude Code's print mode, on the owner's Claude subscription login
instead of an API key.

`claude -p` is an agent harness, so it is stripped down: no tools at all (`--tools ""`), no
user or project settings, hooks or MCP servers, no saved session, and an empty temporary
working directory. It cannot read this project or any recording. What it does receive is the
scenario text and the player's transcribed words, which go to Anthropic; nothing else in
loquor leaves the machine. The rules travel as the system prompt; the transcript only ever
travels on stdin, because process arguments are visible to other local processes.

Verified against Claude Code 2.1.278 (`claude --help`, and one real call): -p,
--output-format json, --json-schema, --system-prompt, --tools, --no-session-persistence,
--strict-mcp-config, --setting-sources, --model; the reply arrives as a dict under
`structured_output`, failures set `is_error` and `api_error_status`; `claude auth status`
prints JSON with `loggedIn`. `--bare` is deliberately not used: it never reads the
subscription login and demands an API key. Measured with `sonnet`: about 3.5-4 s and 1,800
input tokens per reply (the Codex CLI: about 7-9 s and 15,000).
"""

import json
import re
import shutil
import subprocess
from collections.abc import Callable
from tempfile import TemporaryDirectory

from loquor.game.gm import GMFailed, GMReply, GMUnavailable, HistoryItem
from loquor.game.gm_prompt import REPLY_SCHEMA, parse_reply, scene_request, system_rules
from loquor.models import ScenarioSpec

TIMEOUT_SECONDS = 90
DEFAULT_MODEL = "sonnet"
_TRY_LATER_STATUS = {401, 403, 408, 429}
_TRY_LATER_TEXT = re.compile(
    r"log ?in|logged|auth|api key|credential|usage limit|rate limit|quota|network|connect"
    r"|timed? ?out|overloaded",
    re.IGNORECASE,
)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class ClaudeGameMaster:
    def __init__(
        self, model: str | None = None, binary: str = "claude", runner: Runner = subprocess.run
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self.binary = binary
        self.runner = runner
        self.name = f"claude-code:{self.model}"

    def unavailable_reason(self) -> str | None:
        if shutil.which(self.binary) is None:
            return "Claude Code is not installed."
        not_signed_in = "Claude Code is not signed in. Run: claude auth login"
        try:
            status = self.runner(
                [self.binary, "auth", "status"], capture_output=True, text=True, timeout=10
            )
            signed_in = status.returncode == 0 and json.loads(status.stdout).get("loggedIn")
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            return not_signed_in
        return None if signed_in is True else not_signed_in

    def reply(
        self,
        scenario: ScenarioSpec,
        history: list[HistoryItem],
        player_turns_used: int,
        max_player_turns: int,
    ) -> GMReply:
        args = [
            self.binary, "-p", "--output-format", "json",
            "--json-schema", json.dumps(REPLY_SCHEMA),
            "--system-prompt", system_rules(scenario),
            "--tools", "", "--setting-sources", "", "--strict-mcp-config",
            "--no-session-persistence", "--model", self.model,
        ]
        request = scene_request(scenario, history, player_turns_used, max_player_turns)
        with TemporaryDirectory(prefix="loquor-gm-") as workdir:
            try:
                done = self.runner(
                    args, input=request, capture_output=True, text=True,
                    timeout=TIMEOUT_SECONDS, cwd=workdir,
                )
            except FileNotFoundError as error:
                raise GMUnavailable("Claude Code is not installed.") from error
            except subprocess.TimeoutExpired as error:
                raise GMUnavailable("The game master took too long to answer.") from error
        # stdout and stderr can echo the request, and the request holds the transcript:
        # classify them, never pass them on.
        if done.returncode != 0:
            if _TRY_LATER_TEXT.search((done.stderr or "") + (done.stdout or "")):
                raise GMUnavailable("Claude Code could not reach the model. Try again.")
            raise GMFailed(f"Claude Code exited with status {done.returncode}.")
        try:
            result = json.loads(done.stdout)
        except ValueError as error:
            raise GMFailed("Claude Code returned something that is not JSON.") from error
        if not isinstance(result, dict):
            raise GMFailed("Claude Code returned something that is not a result.")
        if result.get("is_error"):
            status = result.get("api_error_status")
            if isinstance(status, int) and (status in _TRY_LATER_STATUS or status >= 500):
                raise GMUnavailable(f"The model is unavailable right now (status {status}).")
            raise GMFailed("The model returned an error.")
        structured = result.get("structured_output")
        if not isinstance(structured, dict):
            raise GMFailed("Claude Code returned no structured reply.")
        return parse_reply(structured)
