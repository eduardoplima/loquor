from pathlib import Path

import pytest

from loquor.rehearsal.script import (
    Checkpoint,
    Script,
    ScriptError,
    apply_texts,
    normalize_text,
    parse_script,
    render_script,
    script_from_json,
    script_to_json,
)

FIXTURE = Path(__file__).parent / "fixtures" / "rehearsal_script.md"
FIXTURE_TEXT = FIXTURE.read_text(encoding="utf-8")
OWNER_SCRIPT = Path("/Users/eduardo/Dev/decicontas.br/docs/apresentacao/roteiro_defesa_30min.md")


def _script() -> Script:
    return parse_script(FIXTURE.read_text(encoding="utf-8"))


def test_parses_every_block_with_target_seconds() -> None:
    s = _script()
    assert [x.target_s for x in s.slides] == [30, 5, 85, 30]
    assert s.total_target_s == 150
    assert s.title == "Título do roteiro"


def test_titles_and_numbers() -> None:
    s = _script()
    assert s.slides[2].n == 3
    assert s.slides[2].title == "Corpo"


def test_text_keeps_paragraphs_and_drops_edge_quotes() -> None:
    s = _script()
    assert '"' not in s.slides[0].text
    assert s.slides[1].text == "Começo."
    assert s.slides[2].text.count("\n\n") == 2
    assert "\n" in s.slides[2].text.split("\n\n")[1]


def test_word_count_is_whitespace_tokens() -> None:
    s = _script()
    assert s.slides[1].word_count == 1
    for slide in s.slides:
        assert slide.word_count == len(slide.text.split())


def test_checkpoints_from_preamble() -> None:
    assert _script().checkpoints == [Checkpoint(2, 40), Checkpoint(4, 130)]


def test_trailing_question_section_is_ignored() -> None:
    s = _script()
    assert not any("Antecipação" in x.title for x in s.slides)
    assert "Resposta de exemplo" not in s.slides[-1].text


def test_no_blocks_raises_script_error() -> None:
    with pytest.raises(ScriptError):
        parse_script("# x\n")


def _blocks(*headers: str, preamble: str = "# T\n") -> str:
    return preamble + "\n".join(f"{h}\n\"texto\"\n" for h in headers)


def test_valid_inline_script_parses() -> None:
    s = parse_script(_blocks("## S1 — A · ⏱ 0:10", "## S2 — B · ⏱ 0:20"))
    assert [x.n for x in s.slides] == [1, 2]


def test_non_contiguous_slide_numbers_raise_script_error() -> None:
    text = _blocks("## S1 — A · ⏱ 0:10", "## S2 — B · ⏱ 0:10", "## S4 — D · ⏱ 0:10")
    with pytest.raises(ScriptError, match="S3"):
        parse_script(text)


def test_out_of_order_slide_numbers_raise_script_error() -> None:
    with pytest.raises(ScriptError):
        parse_script(_blocks("## S2 — B · ⏱ 0:10", "## S1 — A · ⏱ 0:10"))


def test_zero_target_raises_script_error() -> None:
    with pytest.raises(ScriptError, match="S2"):
        parse_script(_blocks("## S1 — A · ⏱ 0:10", "## S2 — B · ⏱ 0:00"))


def test_checkpoint_on_missing_slide_raises_script_error() -> None:
    text = _blocks(
        *(f"## S{n} — X · ⏱ 0:10" for n in range(1, 5)), preamble="# T\nS9 ≈ 1:00\n"
    )
    with pytest.raises(ScriptError, match="S9"):
        parse_script(text)


def test_json_round_trip() -> None:
    s = _script()
    assert script_from_json(script_to_json(s)) == s


@pytest.mark.skipif(not OWNER_SCRIPT.exists(), reason="owner script not present")
def test_owner_script_shape_if_present() -> None:
    s = parse_script(OWNER_SCRIPT.read_text(encoding="utf-8"))
    assert len(s.slides) == 36  # S19 (encoders) added on 2026-11-15
    assert s.total_target_s == 2095
    assert len(s.checkpoints) == 7


def test_normalize_text_applies_the_body_rules() -> None:
    assert normalize_text('  "Olá.\n\n\n\nTchau."\n') == "Olá.\n\nTchau."


def test_normalize_text_refuses_block_breaking_lines() -> None:
    with pytest.raises(ScriptError):
        normalize_text("Olá\n## S9 — x · ⏱ 0:10")
    with pytest.raises(ScriptError):
        normalize_text("Olá\n---\nTchau")


def test_apply_texts_replaces_text_and_word_count_only() -> None:
    script = parse_script(FIXTURE_TEXT)
    out = apply_texts(script, {2: "Começo agora mesmo."})
    assert out.slides[1].text == "Começo agora mesmo."
    assert out.slides[1].word_count == 3
    assert out.slides[1].target_s == script.slides[1].target_s
    assert out.slides[0] == script.slides[0]
    assert out.total_target_s == script.total_target_s
    with pytest.raises(ScriptError):
        apply_texts(script, {9: "x"})


def test_render_script_without_edits_is_the_seed_bytes() -> None:
    assert render_script(FIXTURE_TEXT, {}) == FIXTURE_TEXT


def test_render_script_rewrites_only_edited_blocks() -> None:
    edit = {3: "Novo corpo.\n\nSegundo parágrafo."}
    out = render_script(FIXTURE_TEXT, edit)
    assert parse_script(out).slides[2].text == "Novo corpo.\n\nSegundo parágrafo."
    # Unedited blocks keep their bytes, stray quotes included.
    assert '## S1 — Capa · ⏱ 0:30\n"Bom dia a todos.' in out
    assert "# Antecipação de perguntas" in out
    assert parse_script(out) == apply_texts(parse_script(FIXTURE_TEXT), edit)


def test_render_script_on_a_block_with_a_leading_blank_line() -> None:
    out = render_script(FIXTURE_TEXT, {2: "Começo."})
    assert "## S2 — Divisor · ⏱ 0:05\nComeço.\n\n## S3" in out


def test_render_script_unknown_slide_raises() -> None:
    with pytest.raises(ScriptError):
        render_script(FIXTURE_TEXT, {9: "x"})
