from dataclasses import dataclass
from typing import Literal

Mode = Literal["read_aloud", "spontaneous"]
Language = Literal["en", "fr"]

MODES: tuple[Mode, ...] = ("read_aloud", "spontaneous")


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
