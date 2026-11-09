"""The shared `claude -p` structured-output runner, with the subprocess faked."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fakes import CLAUDE_GOOD, FakeClaude, _result

from loquor.claude_cli import CliFailed, CliUnavailable, run_structured, unavailable_reason

SCHEMA = {"type": "object", "properties": {"x": {"type": "string"}}}
SYSTEM = "You are a careful reviewer."
REQUEST = "<speech>I need [UM] a stamp please</speech>"


def _option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def _run(fake: FakeClaude, **overrides: object) -> dict[str, object]:
    kwargs: dict[str, object] = {"system_prompt": SYSTEM, "request": REQUEST,
                                 "schema": SCHEMA, "model": "sonnet", "runner": fake}
    return run_structured(**{**kwargs, **overrides})  # type: ignore[arg-type]


def test_the_structured_output_is_returned() -> None:
    assert _run(FakeClaude()) == CLAUDE_GOOD


def test_argv_has_no_tools_no_settings_no_session_and_request_only_on_stdin() -> None:
    claude = FakeClaude()
    _run(claude, model="opus", binary="/opt/claude", timeout=30)
    call = claude.calls[0]
    args = call["args"]
    assert args == [
        "/opt/claude", "-p", "--output-format", "json",
        "--json-schema", json.dumps(SCHEMA),
        "--system-prompt", SYSTEM,
        "--tools", "", "--setting-sources", "", "--strict-mcp-config",
        "--no-session-persistence", "--model", "opus",
    ]
    assert "--bare" not in args
    assert call["kwargs"]["input"] == REQUEST
    assert not any("stamp" in arg for arg in args)
    assert call["kwargs"]["timeout"] == 30 and "shell" not in call["kwargs"]
    assert call["kwargs"]["capture_output"] is True and call["kwargs"]["text"] is True


def test_runs_in_an_empty_temporary_directory() -> None:
    claude = FakeClaude()
    _run(claude, tmp_prefix="loquor-test-")
    call = claude.calls[0]
    assert call["cwd_listing"] == []
    workdir = Path(call["kwargs"]["cwd"])
    assert workdir.name.startswith("loquor-test-")
    assert not workdir.exists()


def test_defaults_are_the_claude_binary_and_a_90_second_timeout() -> None:
    claude = FakeClaude()
    _run(claude)
    call = claude.calls[0]
    assert call["args"][:2] == ["claude", "-p"]
    assert call["kwargs"]["timeout"] == 90
    assert Path(call["kwargs"]["cwd"]).name.startswith("loquor-claude-")


@pytest.mark.parametrize(
    ("fake", "error"),
    [
        (FakeClaude(raises=FileNotFoundError("claude")), CliUnavailable),
        (FakeClaude(raises=subprocess.TimeoutExpired("claude", 90)), CliUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=429, structured_output=None)),
         CliUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=401, structured_output=None)),
         CliUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=529, structured_output=None)),
         CliUnavailable),
        (FakeClaude(stdout=_result(is_error=True, api_error_status=400, structured_output=None)),
         CliFailed),
        (FakeClaude(stdout="", returncode=1, stderr="Invalid API key · Please run /login"),
         CliUnavailable),
        (FakeClaude(stdout="", returncode=1, stderr="unknown option --tools"), CliFailed),
        (FakeClaude(stdout="not json"), CliFailed),
        (FakeClaude(stdout="[1, 2]"), CliFailed),
        (FakeClaude(stdout=_result(structured_output=None)), CliFailed),
        (FakeClaude(stdout=_result(structured_output=["not", "a", "dict"])), CliFailed),
    ],
)
def test_failures_are_sorted_into_try_later_and_gave_a_useless_answer(
    fake: FakeClaude, error: type[Exception]
) -> None:
    with pytest.raises(error):
        _run(fake)


@pytest.mark.parametrize(
    "fake",
    [
        FakeClaude(stdout="", returncode=1, stderr="boom: I need [UM] a stamp please"),
        FakeClaude(stdout="", returncode=1, stderr="rate limit: I need [UM] a stamp please"),
        FakeClaude(stdout="I need [UM] a stamp please"),
        FakeClaude(stdout=_result(is_error=True, api_error_status=400,
                                  result="I need [UM] a stamp please")),
    ],
)
def test_error_messages_never_echo_the_request(fake: FakeClaude) -> None:
    with pytest.raises((CliFailed, CliUnavailable)) as caught:
        _run(fake)
    assert "stamp" not in str(caught.value)


def test_unavailable_reason_requires_logged_in_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert "Claude Code" in (unavailable_reason(runner=FakeClaude()) or "")

    monkeypatch.setattr(shutil, "which", lambda _: "/usr/local/bin/claude")

    def status(text: str, code: int = 0):  # type: ignore[no-untyped-def]
        return lambda args, **kw: subprocess.CompletedProcess(args, code, text, "")

    signed_in = status('{"loggedIn": true, "authMethod": "claude.ai"}')
    assert unavailable_reason(runner=signed_in) is None
    for text, code in (('{"loggedIn": false}', 0), ('{"loggedIn": "yes"}', 0), ("[]", 0),
                       ("", 1), ("not json", 0)):
        reason = unavailable_reason(runner=status(text, code))
        assert reason is not None and "claude auth login" in reason, (text, code)


def test_unavailable_reason_asks_the_given_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def which(name: str) -> None:
        seen.append(name)

    monkeypatch.setattr(shutil, "which", which)
    unavailable_reason(binary="/opt/claude", runner=FakeClaude())
    assert seen == ["/opt/claude"]
