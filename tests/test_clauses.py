"""Pause location classification (M5): mid-clause vs end-clause. Pure logic.

The headline metric: clause-boundary pauses are native-like, mid-clause pauses signal
formulation breakdown. The two are never pooled.
"""

from loquor.modeb.clauses import PauseLocation, boundary_gaps, classify_pauses
from loquor.models import Interval


def pause(start: int, end: int) -> Interval:
    return Interval(kind="silence", start_ms=start, end_ms=end)


# words: "I like apples | because they are tasty" (boundary after word 2)
WORD_SPANS: list[tuple[int | None, int | None]] = [
    (300, 400),  # I
    (450, 700),  # like
    (750, 1200),  # apples
    (1900, 2300),  # because
    (2350, 2500),  # they
    (3100, 3300),  # are
    (3350, 3800),  # tasty
]


class TestBoundaryGaps:
    def test_punctuation_labels_mark_boundaries(self) -> None:
        # label after word i => gap i is a boundary
        labels = ["0", "0", ".", "0", "0", "0", "."]
        assert boundary_gaps(labels, clause_starts=[]) == {2, 6}

    def test_clause_start_marks_boundary_before_it(self) -> None:
        # word 3 ("because") starts a subordinate clause => gap 2 is a boundary
        labels = ["0"] * 7
        assert boundary_gaps(labels, clause_starts=[3]) == {2}

    def test_comma_alone_is_not_a_clause_boundary(self) -> None:
        labels = ["0", ",", "0"]
        assert boundary_gaps(labels, clause_starts=[]) == set()

    def test_clause_start_at_word_zero_is_not_a_gap(self) -> None:
        assert boundary_gaps(["0", "0"], clause_starts=[0]) == set()


class TestClassifyPauses:
    def test_pause_at_clause_boundary(self) -> None:
        # pause 1200-1900 sits between 'apples' (word 2) and 'because' (word 3)
        result = classify_pauses([pause(1200, 1900)], WORD_SPANS, boundaries={2})
        assert result == [PauseLocation(pause(1200, 1900), "end_clause", gap=2)]

    def test_pause_mid_clause(self) -> None:
        # pause 2500-3100 between 'they' (4) and 'are' (5): inside the clause
        result = classify_pauses([pause(2500, 3100)], WORD_SPANS, boundaries={2})
        assert result[0].location == "mid_clause"

    def test_leading_and_trailing_pauses_are_edges(self) -> None:
        result = classify_pauses(
            [pause(0, 300), pause(3800, 4200)], WORD_SPANS, boundaries=set()
        )
        assert [r.location for r in result] == ["edge", "edge"]

    def test_no_words_all_edges(self) -> None:
        result = classify_pauses([pause(100, 500)], [], boundaries=set())
        assert result[0].location == "edge"

    def test_untimed_words_are_skipped_for_location(self) -> None:
        spans: list[tuple[int | None, int | None]] = [(300, 400), (None, None), (450, 700)]
        result = classify_pauses([pause(400, 450)], spans, boundaries=set())
        # gap resolves between timed neighbours: word 0 and word 2 -> gap 0? No:
        # the pause is between word 0 and the next TIMED word (index 2); the gap
        # index is that of the last timed word before the pause.
        assert result[0].location == "mid_clause"
        assert result[0].gap == 0


class TestLabelsFromTokens:
    def test_last_subtoken_label_wins_per_word(self) -> None:
        from loquor.modeb.clause_engines import labels_from_tokens

        words = ["apples", "tasty"]
        # joined text: "apples tasty"; 'tasty' split into two subtokens, second gets '.'
        tokens = [(0, 5, "0"), (5, 6, "0"), (7, 9, "0"), (9, 12, ".")]
        assert labels_from_tokens(words, tokens) == ["0", "."]

    def test_word_with_no_tokens_gets_zero(self) -> None:
        from loquor.modeb.clause_engines import labels_from_tokens

        assert labels_from_tokens(["a", "b"], [(0, 1, ",")]) == [",", "0"]
