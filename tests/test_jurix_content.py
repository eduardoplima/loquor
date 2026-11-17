import hashlib
import os
import shutil
from pathlib import Path

import pytest

from loquor.jurix.content import (
    DrillItem,
    LintError,
    item_id,
    load_content,
    load_lexicon,
    split_sentences,
    spoken_form,
)

FIXTURE = Path(__file__).parent / "fixtures" / "jurix"


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    target = tmp_path / "jurix"
    shutil.copytree(FIXTURE, target)
    return target


def _kinds(errors: list[LintError]) -> set[str]:
    return {e.kind for e in errors}


# spoken_form


def test_spoken_form_prefers_the_longest_row_and_never_rescans() -> None:
    say = [("0.8", "zero point eight"), ("0.871", "zero point eight seven one"),
           ("eight", "EIGHT")]
    assert spoken_form("got 0.871 and 0.8.", say) == (
        "got zero point eight seven one and zero point eight.")


def test_spoken_form_alphabetic_rows_match_only_whole_tokens() -> None:
    say = [("LLM", "L L M"), ("F1", "F one"), ("QR", "Q R")]
    assert spoken_form("LLMs and an LLM", say) == "LLMs and an L L M"
    assert spoken_form("F12 or F1, (F1)", say) == "F12 or F one, (F one)"
    assert spoken_form("SQRT QR-code", say) == "SQRT Q R-code"


def test_spoken_form_prefers_the_longer_overlapping_token() -> None:
    say = [("LLM", "L L M"), ("LLMs", "L L Ms")]
    assert spoken_form("LLMs beat one LLM", say) == "L L Ms beat one L L M"


def test_spoken_form_symbol_edges_need_no_boundary() -> None:
    say = [("95%", "ninety-five percent"), ("TCE/RN", "T C E R N")]
    assert spoken_form("at 95%, the TCE/RN", say) == "at ninety-five percent, the T C E R N"


def test_spoken_form_is_case_sensitive_and_identity_without_rows() -> None:
    assert spoken_form("llm", [("LLM", "L L M")]) == "llm"
    assert spoken_form("plain text", []) == "plain text"


# sentences


def test_sentences_split_on_terminal_punctuation_after_collapsing_whitespace() -> None:
    assert split_sentences("One two three.\n\nFour  five six?  Seven eight nine!") == [
        "One two three.", "Four five six?", "Seven eight nine!"]


def test_short_sentences_merge_forward_then_backward() -> None:
    assert split_sentences("Why? Because the court needs it.") == [
        "Why? Because the court needs it."]
    assert split_sentences("We built a corpus. Not proven.") == [
        "We built a corpus. Not proven."]
    assert split_sentences("Yes. No. That is the end.") == ["Yes. No. That is the end."]
    assert split_sentences("Yes.") == ["Yes."]
    assert split_sentences("   ") == []


# items


def test_items_order_ids_and_fields() -> None:
    content = load_content(FIXTURE)
    assert content.lint_errors == []
    kinds = [i.kind for i in content.items]
    assert kinds == sorted(kinds, key=["term", "number", "sentence"].index)
    terms = [i for i in content.items if i.kind == "term"]
    assert [t.display for t in terms] == ["threshold", "BERTimbau", "F1 score"]
    assert terms[2].spoken == "F one score"
    assert terms[0].category == "sounds" and terms[0].note == "th then sh"
    assert terms[1].note is None
    assert terms[0].source == "terms" and terms[0].block_n is None
    numbers = [i for i in content.items if i.kind == "number"]
    assert [(n.display, n.spoken) for n in numbers] == [
        ("0.871", "zero point eight seven one"), ("95%", "ninety-five percent")]
    sentences = [i for i in content.items if i.kind == "sentence"]
    assert [(s.source, s.block_n) for s in sentences] == [
        ("talk", 1), ("talk", 1), ("talk", 1), ("talk", 2), ("talk", 2),
        ("pitch-1", 1), ("pitch-1", 1), ("pitch-3", 1), ("pitch-3", 1), ("qa", 1)]
    assert sentences[2].display == "Why? Because the court needs it."
    assert sentences[3].display == "The best score was 0.871 on the test set."
    assert sentences[3].spoken == "The best score was zero point eight seven one on the test set."
    assert sentences[3].block_title == "Results"
    assert sentences[8].spoken == (
        "The L L Ms scored zero point eight and the L L M alone scored less.")
    assert sentences[-1].display == "Because the data is public. Thank you."
    assert set(content.scripts) == {"talk", "pitch-1", "pitch-3", "qa"}
    assert content.lexicon["bertimbau"][0] == ["b", "er", "t", "ih", "m", "b", "aw"]
    assert len(content.lexicon["bertimbau"]) == 2


def test_item_id_hashes_kind_and_spoken() -> None:
    expected = hashlib.sha1(b"sentence\x00Hello there.").hexdigest()[:12]
    assert item_id("sentence", "Hello there.") == expected
    assert item_id("term", "Hello there.") != expected


def test_identical_sentences_in_two_scripts_share_an_id() -> None:
    sentences = [i for i in load_content(FIXTURE).items if i.kind == "sentence"]
    greetings = [s for s in sentences if s.display == "Good morning, everyone."]
    assert [g.source for g in greetings] == ["talk", "pitch-1", "pitch-3"]
    assert len({g.id for g in greetings}) == 1
    assert isinstance(greetings[0], DrillItem)


# lexicon


def test_lexicon_lowercases_and_rejects_unknown_phones(content_dir: Path) -> None:
    (content_dir / "lexicon.tsv").write_text(
        "word\tarpabet\nZorb\tZ AO R B\nblix\tB L IH0 K S\nblix\tb l qq\n", encoding="utf-8")
    lexicon, errors = load_lexicon(content_dir / "lexicon.tsv")
    assert lexicon == {"zorb": [["z", "ao", "r", "b"]]}
    assert [(e.kind, e.tokens) for e in errors] == [
        ("unknown_phone", ("ih0",)), ("unknown_phone", ("qq",))]


def test_lexicon_flags_phones_the_aligner_cannot_place(content_dir: Path) -> None:
    (content_dir / "lexicon.tsv").write_text("word\tarpabet\ntrix\tTR IH K S\n", encoding="utf-8")
    lexicon, errors = load_lexicon(content_dir / "lexicon.tsv")
    assert lexicon == {"trix": [["tr", "ih", "k", "s"]]}
    assert [(e.kind, e.tokens) for e in errors] == [("unaligned_phone", ("tr",))]


# lint


def test_missing_directory_is_a_single_error(tmp_path: Path) -> None:
    content = load_content(tmp_path / "nope")
    assert [e.kind for e in content.lint_errors] == ["missing_directory"]
    assert content.items == []


def test_missing_files_are_reported_and_the_rest_loads(content_dir: Path) -> None:
    (content_dir / "qa.md").unlink()
    (content_dir / "numbers.tsv").unlink()
    content = load_content(content_dir)
    assert [(e.kind, e.file) for e in content.lint_errors] == [
        ("missing_file", "numbers.tsv"), ("missing_file", "qa.md")]
    assert {i.source for i in content.items} == {"terms", "talk", "pitch-1", "pitch-3"}


def test_malformed_rows_and_headers(content_dir: Path) -> None:
    (content_dir / "terms.tsv").write_text(
        "term\tcategory\tnote\nalone\nok\tnames\t\n\tnames\t\n", encoding="utf-8")
    (content_dir / "say.tsv").write_text("from\tto\nX\tex\n", encoding="utf-8")
    content = load_content(content_dir)
    errors = [(e.kind, e.file, e.item) for e in content.lint_errors]
    assert ("malformed_row", "terms.tsv", "alone") in errors
    assert ("malformed_row", "terms.tsv", "\tnames\t") in errors
    assert ("malformed_header", "say.tsv", "from\tto") in errors
    assert [i.display for i in content.items if i.kind == "term"] == ["ok"]


def test_script_parse_failure_names_the_file(content_dir: Path) -> None:
    (content_dir / "qa.md").write_text("# no blocks here\n", encoding="utf-8")
    content = load_content(content_dir)
    [error] = content.lint_errors
    assert (error.kind, error.file) == ("script", "qa.md")
    assert "no slide blocks" in error.message
    assert "qa" not in content.scripts


def test_unresolved_tokens_digits_and_long_sentences(content_dir: Path) -> None:
    (content_dir / "lexicon.tsv").write_text("word\tarpabet\n", encoding="utf-8")
    (content_dir / "numbers.tsv").write_text(
        "display\tspoken\n4 cases\t4 cases\n", encoding="utf-8")
    long = " ".join(["word"] * 46) + "."
    (content_dir / "qa.md").write_text(
        f"# Q\n\n## S1 — Long · ⏱ 0:30\n{long}\n", encoding="utf-8")
    content = load_content(content_dir)
    found = {(e.kind, e.file, e.tokens) for e in content.lint_errors}
    assert ("unresolved", "terms.tsv", ("BERTimbau",)) in found
    assert ("unresolved", "talk.md", ("BERTimbau",)) in found
    assert ("unresolved", "numbers.tsv", ("4",)) in found
    assert ("digit", "numbers.tsv", ("4",)) in found
    assert ("too_long", "qa.md", ()) in found
    assert _kinds(content.lint_errors) == {"unresolved", "digit", "too_long"}


def test_digits_left_by_a_missing_say_row_are_reported(content_dir: Path) -> None:
    (content_dir / "say.tsv").write_text("display\tspoken\n", encoding="utf-8")
    content = load_content(content_dir)
    digit = [e for e in content.lint_errors if e.kind == "digit"]
    assert {e.file for e in digit} == {"terms.tsv", "talk.md", "pitch_3min.md"}
    assert all(e.tokens for e in digit)


def test_long_display_is_truncated_in_errors(content_dir: Path) -> None:
    text = "Zorblat " + " ".join(["word"] * 30) + "."
    (content_dir / "qa.md").write_text(f"# Q\n\n## S1 — A · ⏱ 0:30\n{text}\n", encoding="utf-8")
    [error] = load_content(content_dir).lint_errors
    assert error.tokens == ("Zorblat",)
    assert len(error.item) <= 60 and error.item.endswith("…")


@pytest.mark.skipif(
    not os.environ.get("LOQUOR_JURIX_DIR")
    or not Path(os.environ.get("LOQUOR_JURIX_DIR", "")).is_dir(),
    reason="LOQUOR_JURIX_DIR is not set to an existing directory",
)
def test_real_content_lints_clean() -> None:
    content = load_content(Path(os.environ["LOQUOR_JURIX_DIR"]))
    assert content.lint_errors == []
