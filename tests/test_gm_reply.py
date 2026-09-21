"""What the game master says is cleaned up before it is stored or spoken. Pure functions."""

import json

from loquor.game.gm import GMReply, Segment, canonical_json, sanitize_reply
from loquor.models import Character, ScenarioSpec

SPEC = ScenarioSpec(
    title="t", language="en", setting="s", player_role="r", goal="g",
    characters=(Character("clerk", "Maren", "d", "female_1"),), max_player_turns=14,
)


def _reply(*segments: tuple[str, str], status: str = "ongoing") -> GMReply:
    return GMReply(tuple(Segment(s, t) for s, t in segments), status)  # type: ignore[arg-type]


def test_known_speakers_and_plain_text_pass_through_unchanged() -> None:
    reply = _reply(("narrator", "Rain hammers the roof."), ("clerk", "We close in ten minutes."))
    assert sanitize_reply(reply, SPEC) == reply


def test_an_unknown_speaker_becomes_the_narrator() -> None:
    clean = sanitize_reply(_reply(("captain", "Ahoy there.")), SPEC)
    assert clean.segments == (Segment("narrator", "Ahoy there."),)


def test_markup_and_stage_directions_are_removed_for_speech() -> None:
    clean = sanitize_reply(
        _reply(("clerk", "**Listen** — *sighs* I need the _letter_. (pause) # Now.")), SPEC
    )
    assert clean.segments[0].text == "Listen — I need the letter. Now."


def test_at_most_three_segments_are_kept() -> None:
    clean = sanitize_reply(_reply(*[("narrator", f"Line {i}.") for i in range(5)]), SPEC)
    assert [s.text for s in clean.segments] == ["Line 0.", "Line 1.", "Line 2."]


def test_a_long_segment_is_cut_at_a_sentence_boundary() -> None:
    sentence = "The clerk shuffles her papers and looks at you over her glasses again. "
    clean = sanitize_reply(_reply(("narrator", sentence * 8)), SPEC)
    text = clean.segments[0].text
    assert len(text.split()) <= 60
    assert text.endswith(".")
    assert text == (sentence * 4).strip()


def test_a_single_overlong_sentence_is_cut_at_the_word_limit() -> None:
    clean = sanitize_reply(_reply(("narrator", "word " * 90)), SPEC)
    assert len(clean.segments[0].text.split()) == 60


def test_segments_that_end_up_empty_are_dropped() -> None:
    clean = sanitize_reply(_reply(("narrator", "*(sighs)*"), ("clerk", "Yes?")), SPEC)
    assert clean.segments == (Segment("clerk", "Yes?"),)


def test_a_reply_with_nothing_speakable_gets_a_neutral_line() -> None:
    clean = sanitize_reply(_reply(("narrator", "***")), SPEC)
    assert len(clean.segments) == 1 and clean.segments[0].speaker == "narrator"
    assert clean.segments[0].text


def test_canonical_json_is_stable_and_round_trips() -> None:
    reply = _reply(("clerk", "L'été, c'est fini."), status="resolved")
    text = canonical_json(reply)
    assert text == canonical_json(reply)
    assert "é" in text  # not \\u-escaped: the history should read as it was spoken
    assert json.loads(text) == {
        "segments": [{"speaker": "clerk", "text": "L'été, c'est fini."}],
        "scene_status": "resolved",
    }
