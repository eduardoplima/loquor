"""The development game master: canned lines, no network, so the turn loop can be tried."""

import pytest

from loquor.game.gm import (
    HistoryItem,
    NoGameMaster,
    ScriptedGameMaster,
    game_master_from_env,
    sanitize_reply,
)
from loquor.models import Character, ScenarioSpec


def _spec(language: str = "en") -> ScenarioSpec:
    return ScenarioSpec(
        title="t", language=language,  # type: ignore[arg-type]
        setting="A cramped harbour office. Rain on the roof.", player_role="r", goal="g",
        characters=(Character("clerk", "Maren", "d", "female_1"),
                    Character("dockhand", "Tobias", "d", "male_1")),
        max_player_turns=14,
    )


def _history(player_turns: int) -> list[HistoryItem]:
    items = [HistoryItem("gm", "{}")]
    for _ in range(player_turns):
        items += [HistoryItem("player", "hello"), HistoryItem("gm", "{}")]
    return items[:-1] if player_turns else []


def test_the_opening_sets_the_scene_and_a_character_speaks() -> None:
    reply = ScriptedGameMaster().reply(_spec(), [], 0, 14)
    assert reply.scene_status == "ongoing"
    assert [s.speaker for s in reply.segments] == ["narrator", "clerk"]
    assert reply.segments[0].text == "A cramped harbour office."


def test_characters_take_turns_answering() -> None:
    gm = ScriptedGameMaster()
    speakers = [gm.reply(_spec(), _history(n), n, 14).segments[0].speaker for n in (1, 2, 3)]
    assert speakers == ["clerk", "dockhand", "clerk"]


def test_the_scene_resolves_after_a_few_turns() -> None:
    gm = ScriptedGameMaster()
    statuses = [gm.reply(_spec(), _history(n), n, 14).scene_status for n in (1, 2, 3, 4)]
    assert statuses == ["ongoing", "ongoing", "ongoing", "resolved"]


def test_it_resolves_at_the_turn_cap_if_that_comes_first() -> None:
    assert ScriptedGameMaster(resolve_after=10).reply(_spec(), _history(6), 6, 6).scene_status == (
        "resolved")


def test_it_is_deterministic_and_needs_no_cleaning() -> None:
    gm = ScriptedGameMaster()
    for n in range(5):
        reply = gm.reply(_spec(), _history(n), n, 14)
        assert reply == gm.reply(_spec(), _history(n), n, 14)
        assert sanitize_reply(reply, _spec()) == reply


def test_it_speaks_the_session_language() -> None:
    reply = ScriptedGameMaster().reply(_spec("fr"), _history(1), 1, 14)
    assert "?" in reply.segments[0].text and reply != ScriptedGameMaster().reply(
        _spec("en"), _history(1), 1, 14)


def test_the_environment_chooses_the_game_master() -> None:
    assert isinstance(game_master_from_env({}), NoGameMaster)
    assert isinstance(game_master_from_env({"LOQUOR_GM": "scripted"}), ScriptedGameMaster)
    assert game_master_from_env({"LOQUOR_GM": "scripted"}).unavailable_reason() is None
    with pytest.raises(ValueError, match="LOQUOR_GM"):
        game_master_from_env({"LOQUOR_GM": "gpt"})
