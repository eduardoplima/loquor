"""Scenario seeds: what a one-shot game is improvised from."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from loquor import db
from loquor.game.scenarios import ScenarioCreate, load_seeds, seed_scenarios

CLERK: dict[str, str] = {
    "id": "clerk", "name": "Maren", "description": "Tired, by the book, fair.",
    "voice_slot": "female_1",
}
DOCKHAND: dict[str, str] = {
    "id": "dockhand", "name": "Tobias", "description": "Friendly and gossipy.",
    "voice_slot": "male_1",
}
VALID: dict[str, object] = {
    "title": "The harbour permit",
    "setting": "A rain-soaked harbour office at night.",
    "player_role": "A courier with a sealed crate.",
    "goal": "Get the export permit stamped before the last ship leaves.",
    "characters": [CLERK, DOCKHAND],
}


def _with(**changes: object) -> dict[str, object]:
    return {**VALID, **changes}


def test_a_complete_scenario_is_accepted_with_defaults() -> None:
    scenario = ScenarioCreate.model_validate(VALID)
    assert scenario.language == "en"
    assert scenario.max_player_turns == 14
    assert [c.id for c in scenario.characters] == ["clerk", "dockhand"]


@pytest.mark.parametrize("count", [0, 4])
def test_a_scenario_has_one_to_three_characters(count: int) -> None:
    slots = ["female_1", "male_1", "male_2", "female_2"]
    characters = [
        {"id": f"c{i}", "name": f"N{i}", "description": "d", "voice_slot": slots[i]}
        for i in range(count)
    ]
    with pytest.raises(ValidationError):
        ScenarioCreate.model_validate(_with(characters=characters))


def test_the_narrator_voice_is_reserved_for_narration() -> None:
    characters = [{**CLERK, "voice_slot": "narrator"}]
    with pytest.raises(ValidationError, match="narrator"):
        ScenarioCreate.model_validate(_with(characters=characters))


def test_a_character_cannot_be_called_narrator() -> None:
    characters = [{**CLERK, "id": "narrator"}]
    with pytest.raises(ValidationError, match="narrator"):
        ScenarioCreate.model_validate(_with(characters=characters))


def test_two_characters_cannot_share_a_voice() -> None:
    characters = [CLERK, {**DOCKHAND, "voice_slot": "female_1"}]
    with pytest.raises(ValidationError, match="voice"):
        ScenarioCreate.model_validate(_with(characters=characters))


def test_character_ids_are_unique_slugs() -> None:
    with pytest.raises(ValidationError, match="unique"):
        ScenarioCreate.model_validate(_with(characters=[CLERK, {**DOCKHAND, "id": "clerk"}]))
    with pytest.raises(ValidationError):
        ScenarioCreate.model_validate(_with(characters=[{**CLERK, "id": "The Clerk!"}]))


@pytest.mark.parametrize("field", ["title", "setting", "player_role", "goal"])
def test_blank_text_fields_are_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        ScenarioCreate.model_validate(_with(**{field: "   "}))


@pytest.mark.parametrize("turns", [5, 21])
def test_turn_cap_is_bounded(turns: int) -> None:
    with pytest.raises(ValidationError):
        ScenarioCreate.model_validate(_with(max_player_turns=turns))


def test_shipped_seeds_are_valid_and_uniquely_keyed() -> None:
    seeds = load_seeds()
    assert len(seeds) >= 3
    assert len({key for key, _ in seeds}) == len(seeds)
    assert {scenario.language for _, scenario in seeds} == {"en", "fr"}


def test_seeding_is_idempotent_and_round_trips(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "loquor.db")
    seed_scenarios(conn)
    seed_scenarios(conn)
    stored = db.list_scenarios(conn)
    assert len(stored) == len(load_seeds())
    assert all(s.seed_key for s in stored)
    first = db.get_scenario(conn, stored[0].id)
    assert first == stored[0]
    assert first is not None and first.characters[0].voice_slot != "narrator"


def test_user_scenarios_can_be_deleted_but_seeds_cannot(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "loquor.db")
    seed_scenarios(conn)
    seed = db.list_scenarios(conn)[0]
    own = db.create_scenario(conn, ScenarioCreate.model_validate(VALID).to_spec())
    assert db.get_scenario(conn, own) is not None
    assert db.delete_scenario(conn, own) == "deleted"
    assert db.delete_scenario(conn, own) == "missing"
    assert db.delete_scenario(conn, seed.id) == "seed"
    assert db.get_scenario(conn, seed.id) is not None


def test_scenarios_filter_by_language(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "loquor.db")
    seed_scenarios(conn)
    assert {s.language for s in db.list_scenarios(conn, "fr")} == {"fr"}
    assert {s.language for s in db.list_scenarios(conn, "en")} == {"en"}


def test_deleting_a_played_scenario_detaches_its_sessions(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "loquor.db")
    own = db.create_scenario(conn, ScenarioCreate.model_validate(VALID).to_spec())
    session_id = conn.execute(
        "INSERT INTO sessions (mode, pause_threshold_ms, created_at, scenario_id, game_status)"
        " VALUES ('dialogue', 250, 't', ?, 'resolved')",
        (own,),
    ).lastrowid
    assert session_id is not None
    assert db.delete_scenario(conn, own) == "deleted"
    session = db.get_session(conn, session_id)
    assert session is not None and session.scenario_id is None  # its snapshot still has it
