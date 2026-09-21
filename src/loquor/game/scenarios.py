"""Scenario validation and the seeds shipped with the app.

A scenario is a seed, not a script: a setting, the player's role, a goal, and one to three
characters. The game master improvises inside it. All shipped content is self-written
(CLAUDE.md trap #7: no publishers' material).
"""

import json
import re
import sqlite3
from pathlib import Path
from typing import get_args

from pydantic import BaseModel, Field, field_validator, model_validator

from loquor import db
from loquor.models import NARRATOR, Character, Language, ScenarioSpec, VoiceSlot

SEEDS_PATH = Path(__file__).with_name("seed_scenarios.json")
CHARACTER_SLOTS = tuple(slot for slot in get_args(VoiceSlot) if slot != NARRATOR)
_SLUG = re.compile(r"[a-z][a-z0-9_]{0,31}")


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value.strip()


class CharacterCreate(BaseModel):
    id: str
    name: str
    description: str
    voice_slot: VoiceSlot

    _strip = field_validator("name", "description")(_not_blank)

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if value == NARRATOR:
            raise ValueError("'narrator' is reserved for narration")
        if not _SLUG.fullmatch(value):
            raise ValueError("must be a lowercase slug such as 'clerk' or 'old_sailor'")
        return value

    @field_validator("voice_slot")
    @classmethod
    def _not_the_narrator_voice(cls, value: VoiceSlot) -> VoiceSlot:
        if value == NARRATOR:
            raise ValueError("the narrator voice is reserved for narration")
        return value


class ScenarioCreate(BaseModel):
    title: str
    language: Language = "en"
    setting: str
    player_role: str
    goal: str
    characters: list[CharacterCreate] = Field(min_length=1, max_length=3)
    max_player_turns: int = Field(default=14, ge=6, le=20)

    _strip = field_validator("title", "setting", "player_role", "goal")(_not_blank)

    @model_validator(mode="after")
    def _characters_are_distinguishable(self) -> "ScenarioCreate":
        ids = [c.id for c in self.characters]
        if len(set(ids)) != len(ids):
            raise ValueError("character ids must be unique")
        slots = [c.voice_slot for c in self.characters]
        if len(set(slots)) != len(slots):
            raise ValueError("each character needs its own voice: two share a voice_slot")
        return self

    def to_spec(self) -> ScenarioSpec:
        return ScenarioSpec(
            title=self.title,
            language=self.language,
            setting=self.setting,
            player_role=self.player_role,
            goal=self.goal,
            characters=tuple(
                Character(c.id, c.name, c.description, c.voice_slot) for c in self.characters
            ),
            max_player_turns=self.max_player_turns,
        )


def load_seeds() -> list[tuple[str, ScenarioCreate]]:
    """The shipped scenarios as (seed_key, scenario), validated like any user scenario."""
    entries = json.loads(SEEDS_PATH.read_text(encoding="utf-8"))
    return [(entry.pop("seed_key"), ScenarioCreate.model_validate(entry)) for entry in entries]


def seed_scenarios(conn: sqlite3.Connection) -> None:
    """Insert shipped scenarios that are not there yet. Safe to call at every start."""
    for seed_key, scenario in load_seeds():
        db.create_scenario(conn, scenario.to_spec(), seed_key=seed_key)
