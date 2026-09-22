"""The Claude Code game master, with the subprocess faked: no network, no quota."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from loquor.game.claude_gm import ClaudeGameMaster
from loquor.game.gm import (
    GMFailed,
    GMReply,
    GMUnavailable,
    HistoryItem,
    Segment,
    canonical_json,
    game_master_from_env,
)
from loquor.game.gm_prompt import REPLY_SCHEMA
from loquor.models import Character, ScenarioSpec

SPEC = ScenarioSpec(
    title="The harbour permit", language="en",
    setting="A rain-soaked harbour office at night.", player_role="A courier.",
    goal="Get the permit stamped without the captain's letter.",
    characters=(Character("clerk", "Maren", "Tired, by the book, fair.", "female_1"),),
    max_player_turns=14,
)
OPENING = GMReply((Segment("narrator", "Rain hammers the roof."),), "ongoing")
HISTORY = [HistoryItem("gm", canonical_json(OPENING)),
           HistoryItem("player", "I need [UM] a stamp please")]
GOOD = {"segments": [{"speaker": "clerk", "text": "Show me the letter?"}],
        "scene_status": "ongoing"}


def _result(**fields: Any) -> str:
    base = {"type": "result", "subtype": "success", "is_error": False, "api_error_status": None,
            "result": json.dumps(GOOD), "structured_output": GOOD}
    return json.dumps({**base, **fields})


class FakeClaude:
    """Stands in for subprocess.run and records how it was called."""

    def __init__(self, stdout: str | None = None, returncode: int = 0, stderr: str = "",
                 raises: Exception | None = None) -> None:
        self.stdout = _result() if stdout is None else stdout
        self.returncode, self.stderr, self.raises = returncode, stderr, raises
        self.calls: list[dict[str, Any]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cwd = Path(kwargs["cwd"])
        self.calls.append({"args": args, "kwargs": kwargs,
                           "cwd_listing": sorted(p.name for p in cwd.iterdir())})
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, self.stderr)


def _option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def test_a_reply_is_read_from_the_structured_output() -> None:
    reply = ClaudeGameMaster(runner=FakeClaude()).reply(SPEC, HISTORY, 1, 14)
    assert reply == GMReply((Segment("clerk", "Show me the letter?"),), "ongoing")


def test_claude_runs_with_no_tools_at_all_in_an_empty_directory() -> None:
    claude = FakeClaude()
    ClaudeGameMaster(runner=claude).reply(SPEC, HISTORY, 1, 14)
    call = claude.calls[0]
    args = call["args"]
    assert args[:2] == ["claude", "-p"]
    assert _option(args, "--tools") == ""  # nothing to read, write or run with
    assert _option(args, "--setting-sources") == ""  # no user or project settings, hooks, MCP
    for flag in ("--no-session-persistence", "--strict-mcp-config"):
        assert flag in args
    assert _option(args, "--output-format") == "json"
    assert json.loads(_option(args, "--json-schema")) == REPLY_SCHEMA
    assert "--bare" not in args  # it would ignore the subscription login and demand an API key
    assert call["cwd_listing"] == []
    assert call["kwargs"]["timeout"] == 90 and "shell" not in call["kwargs"]


def test_the_rules_are_the_system_prompt_and_the_transcript_only_travels_on_stdin() -> None:
    claude = FakeClaude()
    ClaudeGameMaster(runner=claude).reply(SPEC, HISTORY, 1, 14)
    args, stdin = claude.calls[0]["args"], claude.calls[0]["kwargs"]["input"]
    system = _option(args, "--system-prompt")
    assert "game master" in system and "in-fiction speech" in system
    assert "<scenario>" in stdin and "<player_speech>I need [UM] a stamp please" in stdin
    # process arguments are visible to other local processes; what the player said is not
    # among them
    assert not any("stamp" in arg for arg in args)
    assert "<scenario>" not in system


def test_sonnet_is_the_default_and_the_model_can_be_chosen() -> None:
    claude = FakeClaude()
    ClaudeGameMaster(runner=claude).reply(SPEC, [], 0, 14)
    assert _option(claude.calls[0]["args"], "--model") == "sonnet"
    other = FakeClaude()
    gm = ClaudeGameMaster(model="opus", runner=other)
    gm.reply(SPEC, [], 0, 14)
    assert _option(other.calls[0]["args"], "--model") == "opus"
    assert gm.name == "claude-code:opus"


def test_the_working_directory_is_removed_afterwards() -> None:
    claude = FakeClaude()
    ClaudeGameMaster(runner=claude).reply(SPEC, [], 0, 14)
    assert not Path(claude.calls[0]["kwargs"]["cwd"]).exists()


@pytest.mark.parametrize(
    ("fake", "error"),
    [
        (FakeClaude(raises=FileNotFoundError("claude")), GMUnavailable),
        (FakeClaude(raises=subprocess.TimeoutExpired("claude", 90)), GMUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=429, structured_output=None)),
         GMUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=401, structured_output=None)),
         GMUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=529, structured_output=None)),
         GMUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=400, structured_output=None)),
         GMFailed),
        (FakeClaude(stdout="", returncode=1, stderr="Invalid API key · Please run /login"),
         GMUnavailable),
        (FakeClaude(stdout="", returncode=1, stderr="unknown option --tools"), GMFailed),
        (FakeClaude(stdout="not json"), GMFailed),
        (FakeClaude(stdout=_result(structured_output=None)), GMFailed),
        (FakeClaude(stdout=_result(structured_output={"segments": [], "scene_status": "ongoing"})),
         GMFailed),
    ],
)
def test_failures_are_sorted_into_try_later_and_gave_a_useless_answer(
    fake: FakeClaude, error: type[Exception]
) -> None:
    with pytest.raises(error):
        ClaudeGameMaster(runner=fake).reply(SPEC, HISTORY, 1, 14)


def test_an_error_message_never_carries_the_transcript() -> None:
    fake = FakeClaude(stdout="", returncode=1, stderr="boom: I need [UM] a stamp please")
    with pytest.raises(GMFailed) as caught:
        ClaudeGameMaster(runner=fake).reply(SPEC, HISTORY, 1, 14)
    assert "stamp" not in str(caught.value)


def test_availability_reports_a_missing_binary_and_a_missing_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import shutil

    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert "Claude Code" in (ClaudeGameMaster(runner=FakeClaude()).unavailable_reason() or "")

    monkeypatch.setattr(shutil, "which", lambda _: "/usr/local/bin/claude")

    def status(text: str, code: int = 0):  # type: ignore[no-untyped-def]
        return lambda args, **kw: subprocess.CompletedProcess(args, code, text, "")

    signed_in = ClaudeGameMaster(runner=status('{"loggedIn": true, "authMethod": "claude.ai"}'))
    assert signed_in.unavailable_reason() is None
    for text, code in (('{"loggedIn": false}', 0), ("", 1), ("not json", 0)):
        reason = ClaudeGameMaster(runner=status(text, code)).unavailable_reason()
        assert reason is not None and "claude auth login" in reason, (text, code)


def test_the_environment_selects_claude() -> None:
    gm = game_master_from_env({"LOQUOR_GM": "claude"})
    assert isinstance(gm, ClaudeGameMaster) and gm.name == "claude-code:sonnet"
    chosen = game_master_from_env({"LOQUOR_GM": "claude", "LOQUOR_GM_MODEL": "opus"})
    assert isinstance(chosen, ClaudeGameMaster) and chosen.model == "opus"
