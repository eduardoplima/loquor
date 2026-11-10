"""Structured-output calls through Claude Code's print mode, on the owner's Claude
subscription login instead of an API key. Shared by every feature that asks Claude for a
JSON reply (the game master, rehearsal feedback).

`claude -p` is an agent harness, so it is stripped down: no tools at all (`--tools ""`), no
user or project settings, hooks or MCP servers, no saved session, and an empty temporary
working directory. It cannot read this project or any recording. What it does receive is the
system prompt and the request text, which go to Anthropic. The system prompt travels as an
argument; the request, which carries the user's transcribed words, only ever travels on
stdin, because process arguments are visible to other local processes.

Verified against Claude Code 2.1.278 (`claude --help`, and one real call): -p,
--output-format json, --json-schema, --system-prompt, --tools, --no-session-persistence,
--strict-mcp-config, --setting-sources, --model; the reply arrives as a dict under
`structured_output`, failures set `is_error` and `api_error_status`; `claude auth status`
prints JSON with `loggedIn`. `--bare` is deliberately not used: it never reads the
subscription login and demands an API key.
"""

import json
import re
import shutil
import subprocess
from collections.abc import Callable
from tempfile import TemporaryDirectory
from typing import Any

DEFAULT_BINARY = "claude"
_TRY_LATER_STATUS = {401, 403, 408, 429}
_TRY_LATER_TEXT = re.compile(
    r"log ?in|logged|auth|api key|credential|usage limit|rate limit|quota|network|connect"
    r"|timed? ?out|overloaded",
    re.IGNORECASE,
)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]

# Stable messages, so callers can tell the cases apart (and translate them) by value.
NOT_INSTALLED = "Claude Code is not installed."
NOT_SIGNED_IN = "Claude Code is not signed in. Run: claude auth login"
TOO_SLOW = "Claude Code took too long to answer."


class CliUnavailable(Exception):
    """Claude could not be reached or refused for now; trying again later may work."""


class CliFailed(Exception):
    """Claude answered, but not usefully; trying again is unlikely to help."""


def unavailable_reason(binary: str = DEFAULT_BINARY, runner: Runner = subprocess.run) -> str | None:
    """Why `claude -p` cannot be used right now, or None when it is installed and signed in."""
    if shutil.which(binary) is None:
        return NOT_INSTALLED
    try:
        status = runner([binary, "auth", "status"], capture_output=True, text=True, timeout=10)
        signed_in = status.returncode == 0 and json.loads(status.stdout).get("loggedIn")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return NOT_SIGNED_IN
    return None if signed_in is True else NOT_SIGNED_IN


def run_structured(
    *,
    system_prompt: str,
    request: str,
    schema: dict[str, Any],
    model: str,
    binary: str = DEFAULT_BINARY,
    runner: Runner = subprocess.run,
    timeout: float = 90,
    tmp_prefix: str = "loquor-claude-",
) -> dict[str, Any]:
    """One `claude -p` call constrained to `schema`; returns its `structured_output` dict.

    Raises CliUnavailable when a later retry may work and CliFailed when it will not. Neither
    message ever carries the request or Claude's output.
    """
    args = [
        binary, "-p", "--output-format", "json",
        "--json-schema", json.dumps(schema),
        "--system-prompt", system_prompt,
        "--tools", "", "--setting-sources", "", "--strict-mcp-config",
        "--no-session-persistence", "--model", model,
    ]
    with TemporaryDirectory(prefix=tmp_prefix) as workdir:
        try:
            done = runner(
                args, input=request, capture_output=True, text=True,
                timeout=timeout, cwd=workdir,
            )
        except FileNotFoundError as error:
            raise CliUnavailable(NOT_INSTALLED) from error
        except subprocess.TimeoutExpired as error:
            raise CliUnavailable(TOO_SLOW) from error
    # stdout and stderr can echo the request, and the request holds the transcript:
    # classify them, never pass them on.
    if done.returncode != 0:
        if _TRY_LATER_TEXT.search((done.stderr or "") + (done.stdout or "")):
            raise CliUnavailable("Claude Code could not reach the model. Try again.")
        raise CliFailed(f"Claude Code exited with status {done.returncode}.")
    try:
        result = json.loads(done.stdout)
    except ValueError as error:
        raise CliFailed("Claude Code returned something that is not JSON.") from error
    if not isinstance(result, dict):
        raise CliFailed("Claude Code returned something that is not a result.")
    if result.get("is_error"):
        status = result.get("api_error_status")
        if isinstance(status, int) and (status in _TRY_LATER_STATUS or status >= 500):
            raise CliUnavailable(f"The model is unavailable right now (status {status}).")
        raise CliFailed("The model returned an error.")
    structured = result.get("structured_output")
    if not isinstance(structured, dict):
        raise CliFailed("Claude Code returned no structured reply.")
    return structured
