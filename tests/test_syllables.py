"""Text-based syllable estimation: CMUdict first, rule fallback, method recorded."""

from loquor.modeb.syllables import count_syllables, syllable_counts


class TestCountSyllables:
    def test_common_words_via_cmudict(self) -> None:
        assert count_syllables("cat") == (1, "cmudict")
        assert count_syllables("water") == (2, "cmudict")
        assert count_syllables("university") == (5, "cmudict")

    def test_case_and_punctuation_ignored(self) -> None:
        assert count_syllables("Water,") == (2, "cmudict")

    def test_oov_word_falls_back_to_rule(self) -> None:
        count, method = count_syllables("blorptastic")
        assert method == "rule"
        assert count >= 2

    def test_filler_um_uh_counted_as_one(self) -> None:
        # CrisperWhisper emits [UM]/[UH]; they are one-syllable vocalizations
        assert count_syllables("[UM]")[0] == 1
        assert count_syllables("[UH]")[0] == 1

    def test_empty_after_normalization_is_zero(self) -> None:
        assert count_syllables("...") == (0, "none")


class TestSyllableCounts:
    def test_batch_reports_fallback_rate(self) -> None:
        result = syllable_counts(["cat", "water", "blorptastic", "..."])
        assert result.total == 1 + 2 + result.per_word[2][0]
        assert result.per_word[0] == (1, "cmudict")
        assert result.fallback_rate == 0.25  # 1 rule-based of 4
