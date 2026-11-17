from loquor.pronunciation.lexicon import targets


def test_default_behaviour_is_cmudict_only() -> None:
    words = targets("Hello zorblat")
    assert words[0].word == "Hello"
    assert words[0].variants[0] == ["hh", "ah", "l", "ow"]
    assert words[1].variants == []


def test_supplement_resolves_an_unknown_word() -> None:
    words = targets("the BERTimbau model", extra={"bertimbau": [["b", "er", "t", "ih", "m"]]})
    assert words[1].word == "BERTimbau"
    assert words[1].variants == [["b", "er", "t", "ih", "m"]]
    assert words[0].variants and words[2].variants


def test_supplement_wins_over_cmudict() -> None:
    pinned = [["hh", "eh", "l", "ow"]]
    assert targets("hello", extra={"hello": pinned})[0].variants == pinned


def test_supplement_keeps_variant_order_and_drops_duplicates() -> None:
    extra = {"data": [["d", "ey", "t", "ah"], ["d", "ae", "t", "ah"], ["d", "ey", "t", "ah"]]}
    assert targets("data", extra=extra)[0].variants == [
        ["d", "ey", "t", "ah"], ["d", "ae", "t", "ah"]]


def test_contractions_and_fillers_unchanged_with_a_supplement() -> None:
    extra = {"zorblat": [["z", "ao", "r"]]}
    with_extra = targets("I don't [UM] know uh", extra=extra)
    assert with_extra == targets("I don't [UM] know uh")
    assert with_extra[1].word == "don't"
    assert with_extra[1].variants[0] == ["d", "ow", "n", "t"]
    assert with_extra[2].filler and with_extra[2].variants == [["ah", "m"]]
    assert with_extra[4].filler and with_extra[4].variants


def test_curly_apostrophe_reaches_the_supplement() -> None:
    extra = {"jurix's": [["jh", "uh", "r", "ih", "k", "s", "ih", "z"]]}
    assert targets("JURIX’s", extra=extra)[0].variants == extra["jurix's"]
