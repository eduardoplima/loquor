"""The game master edge: what the narrator and the characters say next.

The Protocol is all the turn loop knows. The hosted implementation arrives separately;
tests use a scripted fake. Everything else here is pure.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from loquor.models import NARRATOR, Language, ScenarioSpec

SceneStatus = Literal["ongoing", "resolved", "failed"]

MAX_SEGMENTS = 3
MAX_SEGMENT_WORDS = 60  # a hard ceiling for listening; the prompt asks for far fewer
FALLBACK_LINE = {"en": "There is a pause. What do you do?", "fr": "Un silence. Que faites-vous ?"}


@dataclass(frozen=True)
class Segment:
    speaker: str  # NARRATOR or a scenario character id
    text: str


@dataclass(frozen=True)
class GMReply:
    segments: tuple[Segment, ...]
    scene_status: SceneStatus


@dataclass(frozen=True)
class HistoryItem:
    """One earlier turn, as the game master should see it again: a GM turn carries the
    canonical JSON of what was actually spoken, a player turn the transcript."""

    kind: Literal["gm", "player"]
    text: str


class GMUnavailable(Exception):
    """No credentials, no network, rate limited: retrying later may work."""


class GMFailed(Exception):
    """The service answered but not usefully: refusal, malformed reply, client error."""


class GameMaster(Protocol):
    name: str  # recorded with each game so a report says what narrated it

    def unavailable_reason(self) -> str | None:
        """Why a game cannot start, if that is knowable without spending a request."""
        ...

    def reply(
        self,
        scenario: ScenarioSpec,
        history: list[HistoryItem],
        player_turns_used: int,
        max_player_turns: int,
    ) -> GMReply: ...


class NoGameMaster:
    """Stands in when no game master is configured: everything else keeps working."""

    name = "none"

    def unavailable_reason(self) -> str | None:
        return "No game master is configured."

    def reply(
        self,
        scenario: ScenarioSpec,
        history: list[HistoryItem],
        player_turns_used: int,
        max_player_turns: int,
    ) -> GMReply:
        raise GMUnavailable("No game master is configured.")


@dataclass(frozen=True)
class _Script:
    greeting: str
    replies: tuple[str, ...]
    closing_line: str
    closing_narration: str


_SCRIPTS: dict[Language, _Script] = {
    "en": _Script(
        greeting="Hello there. What can I do for you?",
        replies=(
            "I see. Tell me a little more about that.",
            "Hmm. And why should I agree to that?",
            "What happens if I say no?",
        ),
        closing_line="All right. You have convinced me.",
        closing_narration="And so the matter is settled.",
    ),
    "fr": _Script(
        greeting="Bonjour. Que puis-je faire pour vous ?",
        replies=(
            "Je vois. Pouvez-vous m'en dire un peu plus ?",
            "Hum. Et pourquoi devrais-je accepter ?",
            "Que se passe-t-il si je refuse ?",
        ),
        closing_line="Très bien. Vous m'avez convaincu.",
        closing_narration="Et c'est ainsi que l'affaire est réglée.",
    ),
}


class ScriptedGameMaster:
    """Development only: canned lines, no network. It ignores what the player says, so it
    exercises the turn loop, the voices and the analysis, not the story. Select it with
    LOQUOR_GM=scripted."""

    name = "scripted"

    def __init__(self, resolve_after: int = 4) -> None:
        self.resolve_after = resolve_after

    def unavailable_reason(self) -> str | None:
        return None

    def reply(
        self,
        scenario: ScenarioSpec,
        history: list[HistoryItem],
        player_turns_used: int,
        max_player_turns: int,
    ) -> GMReply:
        script = _SCRIPTS[scenario.language]
        characters = scenario.characters
        if not history:
            first_sentence = _SENTENCE_END.split(scenario.setting.strip())[0]
            return GMReply(
                (Segment(NARRATOR, first_sentence), Segment(characters[0].id, script.greeting)),
                "ongoing",
            )
        speaker = characters[(player_turns_used - 1) % len(characters)].id
        if player_turns_used >= min(self.resolve_after, max_player_turns):
            return GMReply(
                (Segment(speaker, script.closing_line),
                 Segment(NARRATOR, script.closing_narration)),
                "resolved",
            )
        line = script.replies[(player_turns_used - 1) % len(script.replies)]
        return GMReply((Segment(speaker, line),), "ongoing")


def game_master_from_env(env: Mapping[str, str]) -> GameMaster:
    """Which game master the server starts with. Unset means none: games cannot start, and
    everything else works."""
    choice = env.get("LOQUOR_GM", "")
    if choice == "":
        return NoGameMaster()
    if choice == "scripted":
        return ScriptedGameMaster()
    if choice == "codex":
        from loquor.game.codex_gm import CodexGameMaster  # imports this module

        return CodexGameMaster(model=env.get("LOQUOR_GM_MODEL") or None)
    if choice == "claude":
        from loquor.game.claude_gm import ClaudeGameMaster  # imports this module

        return ClaudeGameMaster(model=env.get("LOQUOR_GM_MODEL") or None)
    raise ValueError(
        f"LOQUOR_GM={choice!r} is not a known game master "
        "(known: 'scripted', 'claude', 'codex')"
    )


_BRACKETED = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_STAGE_DIRECTION = re.compile(r"(?<![\w*])\*[^*\n]+\*(?![\w*])")  # *sighs*, but not **bold**
_MARKUP = re.compile(r"[*_#`~>|]+")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def _speakable(text: str) -> str:
    text = _BRACKETED.sub(" ", text)
    text = text.replace("**", "\x00")  # protect bold so its words survive
    text = _STAGE_DIRECTION.sub(" ", text)
    text = _MARKUP.sub("", text.replace("\x00", ""))
    return re.sub(r"\s+", " ", text).strip()


def _clamp(text: str) -> str:
    if len(text.split()) <= MAX_SEGMENT_WORDS:
        return text
    kept: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        if len(" ".join([*kept, sentence]).split()) > MAX_SEGMENT_WORDS:
            break
        kept.append(sentence)
    if kept:
        return " ".join(kept)
    return " ".join(text.split()[:MAX_SEGMENT_WORDS])


def sanitize_reply(reply: GMReply, scenario: ScenarioSpec) -> GMReply:
    """Make a reply safe to speak and to store: known speakers only, no markup or stage
    directions, a bounded length. The result is what the player hears and what goes back
    to the game master as history."""
    known = {NARRATOR, *(c.id for c in scenario.characters)}
    segments = []
    for segment in reply.segments:
        text = _clamp(_speakable(segment.text))
        if text:
            speaker = segment.speaker if segment.speaker in known else NARRATOR
            segments.append(Segment(speaker, text))
    if not segments:
        segments = [Segment(NARRATOR, FALLBACK_LINE[scenario.language])]
    return GMReply(tuple(segments[:MAX_SEGMENTS]), reply.scene_status)


def canonical_json(reply: GMReply) -> str:
    """One byte-stable serialisation, stored once and replayed verbatim as history."""
    return json.dumps(
        {
            "segments": [{"speaker": s.speaker, "text": s.text} for s in reply.segments],
            "scene_status": reply.scene_status,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
