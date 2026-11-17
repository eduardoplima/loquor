from pathlib import Path

from fakes import FakeLexiconAssessor, FakePronunciationAssessor

from loquor.jurix.assess import assess_item
from loquor.jurix.content import DrillItem
from loquor.jurix.service import (
    JurixService,
    attach_word_playback,
    attempt_score,
    spoken_words,
    weak_words,
)
from loquor.pronunciation.models import AssessmentResult, WordAssessment


def item(item_id: str, spoken: str) -> DrillItem:
    return DrillItem(item_id, "sentence", "talk", 1, "T", None, None, spoken, spoken)


def result(**scores: float | None) -> AssessmentResult:
    """A result with one word per keyword; None means not assessed."""
    words = [
        WordAssessment(position=i, word=w, status="experimental" if s is not None else
                       "not_assessed", score=s)
        for i, (w, s) in enumerate(scores.items())
    ]
    return AssessmentResult(model_version="m", transcript=" ".join(scores), words=words)


def test_weak_words_orders_lowest_first_with_linked_items() -> None:
    items = [item("i1", "the threshold is low"), item("i2", "A threshold again"),
             item("i3", "nothing here")]
    ranked = weak_words([result(threshold=40.0, the=90.0)], items)
    assert [w.word for w in ranked] == ["threshold", "the"]
    assert ranked[0].mean_score == 40.0 and ranked[0].n == 1
    assert ranked[0].item_ids == ["i1", "i2"]
    assert ranked[1].item_ids == ["i1"]


def test_weak_words_uses_only_the_last_three_attempts() -> None:
    history = [result(word=10.0), result(word=10.0), result(word=60.0), result(word=70.0),
               result(word=80.0)]
    [row] = weak_words(history, [])
    assert row.mean_score == 70.0 and row.n == 3 and row.item_ids == []


def test_weak_words_skips_unscored_words_and_lowercases() -> None:
    ranked = weak_words([result(Gone=None, Kept=50.0), result(kept=70.0)], [])
    assert [(w.word, w.mean_score, w.n) for w in ranked] == [("kept", 60.0, 2)]


def test_weak_words_counts_repeats_within_an_attempt_once() -> None:
    twice = AssessmentResult(model_version="m", transcript="a a", words=[
        WordAssessment(position=0, word="a", status="experimental", score=20.0),
        WordAssessment(position=1, word="a", status="experimental", score=40.0),
    ])
    [row] = weak_words([twice], [])
    assert (row.mean_score, row.n) == (30.0, 1)


def test_weak_words_returns_the_twenty_lowest() -> None:
    scores = {f"w{i:02d}": float(i) for i in range(30)}
    ranked = weak_words([result(**scores)], [])
    assert len(ranked) == 20
    assert [w.word for w in ranked][:3] == ["w00", "w01", "w02"]


def test_weak_words_ties_break_alphabetically() -> None:
    assert [w.word for w in weak_words([result(b=50.0, a=50.0)], [])] == ["a", "b"]


def test_spoken_words_matches_the_alignment_tokenisation() -> None:
    assert spoken_words("It’s F one, well-known.") == {"it's", "f", "one", "well", "known"}


def test_attempt_score_is_the_mean_of_scored_words() -> None:
    assert attempt_score(result(a=50.0, b=None, c=71.0)) == 60.5
    assert attempt_score(result(a=None)) is None


def test_playback_windows_stay_inside_their_neighbours() -> None:
    res = AssessmentResult(model_version="m", transcript="a b c", words=[
        WordAssessment(position=0, word="a", status="experimental", score=1.0,
                       start_ms=100, end_ms=300),
        WordAssessment(position=1, word="b", status="experimental", score=1.0,
                       start_ms=320, end_ms=500),
        WordAssessment(position=2, word="c", status="not_assessed"),
    ])
    attach_word_playback(res, duration_ms=520)
    a, b, c = res.words
    assert (a.playback_start_ms, a.playback_end_ms) == (40, 320)
    assert (b.playback_start_ms, b.playback_end_ms) == (300, 520)
    assert c.playback_start_ms is None and c.playback_end_ms is None


def test_assess_item_passes_the_lexicon_when_the_assessor_takes_one(tmp_path: Path) -> None:
    lexicon = {"bertimbau": [["b", "er"]]}
    assessor = FakeLexiconAssessor()
    assess_item(assessor, tmp_path / "a.wav", "hello", lexicon)
    assert assessor.lexicon_calls == [("hello", lexicon)]


def test_assess_item_falls_back_to_plain_assess(tmp_path: Path) -> None:
    assessor = FakePronunciationAssessor()
    out = assess_item(assessor, tmp_path / "a.wav", "hello", {"x": [["a"]]})
    assert assessor.calls == [(tmp_path / "a.wav", "hello")]
    assert out.transcript == "hello"


def test_service_without_a_directory_is_empty_and_unconfigured() -> None:
    service = JurixService(None)
    assert not service.configured and service.content.items == []
    service.reload()
    assert service.find_item("nope") is None


def test_find_item_tolerates_shared_ids() -> None:
    service = JurixService(Path(__file__).parent / "fixtures" / "jurix")
    found = service.find_item("9df720c4289b")
    assert found is not None and found.spoken == "Good morning, everyone."
