from dataclasses import dataclass
from typing import Literal

Mode = Literal["read_aloud", "spontaneous"]

MODES: tuple[Mode, ...] = ("read_aloud", "spontaneous")


@dataclass(frozen=True)
class Session:
    id: int
    mode: Mode
    pause_threshold_ms: int
    created_at: str
    config_snapshot: str | None


@dataclass(frozen=True)
class Recording:
    id: int
    session_id: int
    wav_path: str
    sample_rate: int
    duration_ms: int
    capture_meta: str | None
