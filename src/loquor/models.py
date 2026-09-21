from dataclasses import dataclass
from typing import Literal

# Drills are the two original modes. Dialogue (the game) is a third mode whose metrics are
# pooled per game session; none of the three ever shares an axis with another.
DrillMode = Literal["read_aloud", "spontaneous"]
Mode = Literal["read_aloud", "spontaneous", "dialogue"]
Language = Literal["en", "fr"]
GameStatus = Literal["ongoing", "resolved", "failed", "turn_cap", "abandoned"]

MODES: tuple[Mode, ...] = ("read_aloud", "spontaneous", "dialogue")


@dataclass(frozen=True)
class Session:
    id: int
    mode: Mode
    pause_threshold_ms: int
    created_at: str
    config_snapshot: str | None
    text_id: int | None = None
    prompt_id: int | None = None
    language: Language = "en"
    scenario_id: int | None = None
    game_status: GameStatus | None = None


@dataclass(frozen=True)
class PromptItem:
    id: int
    title: str
    body: str
    difficulty: str | None
    created_at: str
    language: Language = "en"


@dataclass(frozen=True)
class TextItem:
    id: int
    title: str
    body: str
    difficulty: str | None
    created_at: str
    language: Language = "en"


IntervalKind = Literal["speech", "silence"]


@dataclass(frozen=True)
class Interval:
    kind: IntervalKind
    start_ms: int
    end_ms: int

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True)
class Recording:
    id: int
    session_id: int
    wav_path: str
    sample_rate: int
    duration_ms: int
    capture_meta: str | None
