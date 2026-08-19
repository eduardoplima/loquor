"""Word-level diff of an ASR transcript against a reference text (Mode A).

Alignment is Needleman-Wunsch over normalized words; output ops are anchored to
reference positions so the passage can be re-rendered with markup.
"""

from loquor.modea.word_diff import DiffOp, diff_words


class TestDiffWords:
    def test_perfect_reading(self) -> None:
        result = diff_words(["the", "cat", "sat"], ["the", "cat", "sat"])
        assert [o.op for o in result] == ["match", "match", "match"]
        assert [o.spoken_index for o in result] == [0, 1, 2]

    def test_skipped_word(self) -> None:
        result = diff_words(["the", "big", "cat"], ["the", "cat"])
        assert [(o.op, o.ref_word) for o in result] == [
            ("match", "the"),
            ("skip", "big"),
            ("match", "cat"),
        ]
        assert result[1].spoken_index is None

    def test_inserted_word(self) -> None:
        result = diff_words(["the", "cat"], ["the", "small", "cat"])
        assert [(o.op, o.ref_word, o.spoken_word) for o in result] == [
            ("match", "the", "the"),
            ("insert", None, "small"),
            ("match", "cat", "cat"),
        ]

    def test_substituted_word(self) -> None:
        result = diff_words(["the", "cat", "sat"], ["the", "bat", "sat"])
        assert [(o.op, o.ref_word, o.spoken_word) for o in result] == [
            ("match", "the", "the"),
            ("substitute", "cat", "bat"),
            ("match", "sat", "sat"),
        ]

    def test_case_and_punctuation_normalized(self) -> None:
        result = diff_words(["The", "cat,", "sat."], ["the", "CAT", "sat"])
        assert all(o.op == "match" for o in result)

    def test_empty_speech_is_all_skips(self) -> None:
        result = diff_words(["a", "b"], [])
        assert [o.op for o in result] == ["skip", "skip"]

    def test_substitution_preferred_over_skip_plus_insert_for_similar_words(self) -> None:
        # "cet" is nearly "cat": one substitution, not skip+insert
        result = diff_words(["cat"], ["cet"])
        assert [o.op for o in result] == ["substitute"]

    def test_dissimilar_word_still_aligns_as_substitution_between_matches(self) -> None:
        result = diff_words(["the", "cat", "sat"], ["the", "dog", "sat"])
        assert [o.op for o in result] == ["match", "substitute", "match"]

    def test_accuracy_ratio(self) -> None:
        from loquor.modea.word_diff import accuracy

        result = diff_words(["the", "big", "cat", "sat"], ["the", "cat", "sat"])
        assert accuracy(result) == 0.75  # 3 of 4 reference words read correctly

    def test_ref_indices_cover_reference_in_order(self) -> None:
        result = diff_words(["a", "b", "c"], ["x", "b", "y", "z"])
        ref_indices = [o.ref_index for o in result if o.ref_index is not None]
        assert ref_indices == [0, 1, 2]


def test_diffop_is_frozen() -> None:
    import dataclasses

    import pytest

    op = DiffOp(op="match", ref_index=0, ref_word="a", spoken_index=0, spoken_word="a")
    with pytest.raises(dataclasses.FrozenInstanceError):
        op.op = "skip"  # type: ignore[misc]
