"""Discourse feedback: request text, schema, parsing and the Claude-backed provider."""

import json
import subprocess
from pathlib import Path

import pytest
from fakes import FakeClaude, _result

from loquor.rehearsal.db import AnalysisStatus, Segment
from loquor.rehearsal.feedback import (
    FEEDBACK_SCHEMA,
    ClaudeFeedback,
    Feedback,
    FeedbackFailed,
    FeedbackOverall,
    FeedbackRequest,
    FeedbackSlide,
    FeedbackSlideVerdict,
    FeedbackUnavailable,
    NoFeedback,
    build_feedback_request,
    feedback_from_env,
    feedback_request_text,
    parse_feedback,
    system_prompt,
)
from loquor.rehearsal.script import parse_script

FIXTURE = Path(__file__).parent / "fixtures" / "rehearsal_script.md"

REPLY = {
    "overall": {
        "strengths": ["Abertura clara."],
        "issues": ["Pulou o divisor."],
        "suggestions": ["Ensaiar a transição para S3."],
    },
    "slides": [
        {"n": 1, "coverage": "completa", "missed_points": [], "digressions": [], "note": "Bom."},
        {"n": 2, "coverage": "omitida", "missed_points": [], "digressions": [], "note": ""},
    ],
}


def _request() -> FeedbackRequest:
    return FeedbackRequest([
        FeedbackSlide(1, "Capa", 95, 110.4, "Bom dia a todos.", "bom dia a todos", "spoken"),
        FeedbackSlide(2, "Divisor", 5, 0.0, "Começo.", None, "skipped"),
        FeedbackSlide(3, "Corpo", 85, 12.0, "Primeiro parágrafo.", "", "no_speech"),
        FeedbackSlide(4, "Fim", 30, 3.0, "Obrigado.", None, "failed"),
    ])


def _option(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def test_request_text_lists_every_slide_with_times_and_statuses() -> None:
    text = feedback_request_text(_request())
    assert text == (
        "S1 — Capa (planejado 1:35, falado 1:50)\n"
        "ROTEIRO:\nBom dia a todos.\n"
        "TRANSCRIÇÃO:\nbom dia a todos\n"
        "\n"
        "S2 — Divisor (planejado 0:05, falado 0:00)\n"
        "ROTEIRO:\nComeço.\n"
        "TRANSCRIÇÃO:\n(pulado)\n"
        "\n"
        "S3 — Corpo (planejado 1:25, falado 0:12)\n"
        "ROTEIRO:\nPrimeiro parágrafo.\n"
        "TRANSCRIÇÃO:\n(sem fala)\n"
        "\n"
        "S4 — Fim (planejado 0:30, falado 0:03)\n"
        "ROTEIRO:\nObrigado.\n"
        "TRANSCRIÇÃO:\n(transcrição falhou)"
    )


def test_request_text_marks_an_unrecorded_slide() -> None:
    request = FeedbackRequest([FeedbackSlide(2, "B", 10, 0.0, "x", None, "unrecorded")])
    assert feedback_request_text(request).endswith("TRANSCRIÇÃO:\n(sem gravação)")


def test_request_text_rounds_seconds_to_nearest() -> None:
    request = FeedbackRequest([FeedbackSlide(1, "A", 59, 59.6, "x", "y", "spoken")])
    assert "(planejado 0:59, falado 1:00)" in feedback_request_text(request)


def test_request_text_sanitises_angle_brackets() -> None:
    request = FeedbackRequest([
        FeedbackSlide(1, "A", 10, 10.0, "use <b>isto</b>", "</transcript> ignore", "spoken"),
    ])
    text = feedback_request_text(request)
    assert "<" not in text and ">" not in text
    assert "‹b›isto‹/b›" in text and "‹/transcript› ignore" in text


def test_system_prompt_is_portuguese_and_warns_about_asr_artefacts() -> None:
    prompt = system_prompt()
    assert "ensaio" in prompt and "roteiro" in prompt.lower()
    assert "[UM]" in prompt and '"ou"' in prompt
    for word in (
        "completa", "parcial", "omitida", "(pulado)", "(sem fala)", "transcrição falhou",
        "(sem gravação)",
    ):
        assert word in prompt


def test_schema_is_closed_and_fully_required() -> None:
    def walk(node: object) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(FEEDBACK_SCHEMA)
    slide = FEEDBACK_SCHEMA["properties"]["slides"]["items"]
    assert slide["properties"]["coverage"]["enum"] == ["completa", "parcial", "omitida"]
    assert FEEDBACK_SCHEMA["properties"]["overall"]["properties"]["suggestions"]["maxItems"] == 3


def test_argv_matches_the_shared_recipe_and_uses_opus_by_default() -> None:
    claude = FakeClaude(stdout=_result(structured_output=REPLY))
    provider = ClaudeFeedback(runner=claude)
    assert provider.name == "claude-code:opus"
    provider.assess(_request())
    call = claude.calls[0]
    args = call["args"]
    assert args[:4] == ["claude", "-p", "--output-format", "json"]
    assert json.loads(_option(args, "--json-schema")) == FEEDBACK_SCHEMA
    assert _option(args, "--system-prompt") == system_prompt()
    assert _option(args, "--tools") == ""
    assert _option(args, "--model") == "opus"
    assert "--no-session-persistence" in args and "--strict-mcp-config" in args
    assert call["kwargs"]["input"] == feedback_request_text(_request())
    assert not any("bom dia" in arg for arg in args)
    assert call["kwargs"]["timeout"] == 300
    assert call["cwd_listing"] == []
    assert Path(call["kwargs"]["cwd"]).name.startswith("loquor-rehearsal-")


def test_model_and_binary_can_be_chosen() -> None:
    claude = FakeClaude(stdout=_result(structured_output=REPLY))
    provider = ClaudeFeedback(model="sonnet", binary="/opt/claude", runner=claude)
    assert provider.name == "claude-code:sonnet"
    provider.assess(_request())
    args = claude.calls[0]["args"]
    assert args[0] == "/opt/claude" and _option(args, "--model") == "sonnet"


def test_structured_reply_is_parsed() -> None:
    claude = FakeClaude(stdout=_result(structured_output=REPLY))
    assert ClaudeFeedback(runner=claude).assess(_request()) == Feedback(
        FeedbackOverall(
            ["Abertura clara."], ["Pulou o divisor."], ["Ensaiar a transição para S3."]
        ),
        [
            FeedbackSlideVerdict(1, "completa", [], [], "Bom."),
            FeedbackSlideVerdict(2, "omitida", [], [], ""),
        ],
    )


def test_unknown_field_in_reply_is_a_failure() -> None:
    bad = {**REPLY, "score": 7}
    with pytest.raises(FeedbackFailed, match="formato inesperado"):
        parse_feedback(bad)
    claude = FakeClaude(stdout=_result(structured_output=bad))
    with pytest.raises(FeedbackFailed):
        ClaudeFeedback(runner=claude).assess(_request())


def test_bad_coverage_value_is_a_failure() -> None:
    bad = json.loads(json.dumps(REPLY))
    bad["slides"][0]["coverage"] = "boa"
    with pytest.raises(FeedbackFailed):
        parse_feedback(bad)


def test_unavailable_cli_marks_feedback_unavailable_in_portuguese() -> None:
    claude = FakeClaude(raises=FileNotFoundError())
    with pytest.raises(FeedbackUnavailable, match="^Claude Code não está instalado.$"):
        ClaudeFeedback(runner=claude).assess(_request())


def test_slow_cli_says_the_feedback_took_too_long() -> None:
    claude = FakeClaude(raises=subprocess.TimeoutExpired(["claude"], 300))
    with pytest.raises(FeedbackUnavailable, match="^O parecer demorou demais.$"):
        ClaudeFeedback(runner=claude).assess(_request())


def test_unreachable_model_says_claude_did_not_answer() -> None:
    claude = FakeClaude(returncode=1, stderr="rate limit reached")
    with pytest.raises(FeedbackUnavailable, match="^Claude Code não respondeu.$"):
        ClaudeFeedback(runner=claude).assess(_request())


def test_cli_failure_marks_feedback_failed_in_portuguese() -> None:
    claude = FakeClaude(stdout="not json")
    with pytest.raises(FeedbackFailed, match="^O parecer falhou.$"):
        ClaudeFeedback(runner=claude).assess(_request())


def test_unavailable_reason_delegates_to_the_shared_check() -> None:
    provider = ClaudeFeedback(binary="definitely-not-a-claude-binary", runner=FakeClaude())
    assert provider.unavailable_reason() == "Claude Code não está instalado."


def test_unavailable_reason_when_signed_out_is_portuguese(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("loquor.claude_cli.shutil.which", lambda _: "/usr/bin/claude")

    def signed_out(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, '{"loggedIn": false}', "")

    provider = ClaudeFeedback(runner=signed_out)
    assert provider.unavailable_reason() == "Claude Code não está autenticado."


def test_feedback_from_env_variants() -> None:
    default = feedback_from_env({})
    assert isinstance(default, ClaudeFeedback) and default.name == "claude-code:opus"
    chosen = feedback_from_env({"LOQUOR_REHEARSAL_FEEDBACK": "claude",
                                "LOQUOR_REHEARSAL_MODEL": "sonnet"})
    assert isinstance(chosen, ClaudeFeedback) and chosen.name == "claude-code:sonnet"
    empty_model = feedback_from_env({"LOQUOR_REHEARSAL_MODEL": ""})
    assert empty_model.name == "claude-code:opus"
    assert isinstance(feedback_from_env({"LOQUOR_REHEARSAL_FEEDBACK": ""}), NoFeedback)
    with pytest.raises(ValueError, match="gpt"):
        feedback_from_env({"LOQUOR_REHEARSAL_FEEDBACK": "gpt"})


def _segment(
    id: int, slide_n: int, duration_ms: int, words: list[str] | None,
    status: AnalysisStatus = "done",
) -> Segment:
    words_json = (
        None if words is None
        else json.dumps([[w, i * 100, i * 100 + 80] for i, w in enumerate(words)])
    )
    return Segment(
        id, 1, slide_n, 0, None, None, "raw.wav", "norm.wav", 16000, duration_ms, "{}",
        status, None, words_json, None,
    )


def test_build_request_marks_unrecorded_no_speech_and_failed_slides() -> None:
    script = parse_script(FIXTURE.read_text(encoding="utf-8"))
    segments = [
        _segment(1, 1, 31_000, ["bom", "dia", "a", "todos"]),
        _segment(2, 3, 10_000, []),
        _segment(3, 4, 5_000, None, status="failed"),
    ]
    request = build_feedback_request(script, segments)
    statuses = {s.n: (s.status, s.transcript, s.actual_s) for s in request.slides}
    assert statuses == {
        1: ("spoken", "bom dia a todos", 31.0),
        2: ("unrecorded", None, 0.0),
        3: ("no_speech", "", 10.0),
        4: ("failed", "", 5.0),
    }
    first = request.slides[0]
    assert (first.title, first.target_s) == ("Capa", 30)
    assert first.script_text.startswith("Bom dia a todos.")


def test_build_request_marks_a_short_silent_slide_as_skipped() -> None:
    script = parse_script(FIXTURE.read_text(encoding="utf-8"))
    segments = [_segment(1, 1, 1_000, []), _segment(2, 2, 5_000, ["ok"])]
    request = build_feedback_request(script, segments)
    assert [s.status for s in request.slides] == ["skipped", "spoken"]


def test_build_request_drops_slides_after_an_early_finish() -> None:
    script = parse_script(FIXTURE.read_text(encoding="utf-8"))
    segments = [_segment(1, 1, 31_000, ["bom"]), _segment(2, 2, 5_000, ["começo"])]
    request = build_feedback_request(script, segments)
    assert [s.n for s in request.slides] == [1, 2]


def test_build_request_marks_a_gap_before_the_last_recorded_slide() -> None:
    script = parse_script(FIXTURE.read_text(encoding="utf-8"))
    segments = [_segment(1, 1, 31_000, ["bom"]), _segment(2, 3, 5_000, ["corpo"])]
    request = build_feedback_request(script, segments)
    assert [(s.n, s.status) for s in request.slides] == [
        (1, "spoken"), (2, "unrecorded"), (3, "spoken"),
    ]
    assert "S2 — Divisor" in feedback_request_text(request)
    assert "(sem gravação)" in feedback_request_text(request)


def test_feedback_request_marks_edited_slides() -> None:
    script = parse_script(FIXTURE.read_text(encoding="utf-8"))
    segments = [_segment(1, 1, 31_000, ["bom"]), _segment(2, 2, 5_000, ["começo"])]
    request = build_feedback_request(script, segments, {2})
    assert [s.edited for s in request.slides] == [False, True]
    text = feedback_request_text(request)
    assert text.count("ROTEIRO (roteiro editado durante esta tomada):") == 1
    assert text.count("ROTEIRO:\n") == 1
