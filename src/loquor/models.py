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


# Voices are named by role, never by engine voice id: a scenario outlives the TTS engine.
VoiceSlot = Literal["narrator", "female_1", "female_2", "male_1", "male_2"]
NARRATOR: VoiceSlot = "narrator"


@dataclass(frozen=True)
class Character:
    id: str  # slug the game master uses as the speaker of a line
    name: str
    description: str
    voice_slot: VoiceSlot


@dataclass(frozen=True)
class ScenarioSpec:
    """What a one-shot game is improvised from. Self-written content only."""

    title: str
    language: Language
    setting: str
    player_role: str
    goal: str
    characters: tuple[Character, ...]
    max_player_turns: int


@dataclass(frozen=True)
class Scenario:
    id: int
    spec: ScenarioSpec
    seed_key: str | None  # set only for the scenarios shipped with the app
    created_at: str

    @property
    def language(self) -> Language:
        return self.spec.language

    @property
    def characters(self) -> tuple[Character, ...]:
        return self.spec.characters


SpeakerKind = Literal["gm", "player"]
TurnOutcome = Literal["spoken", "no_speech"]
AnalysisStatus = Literal["pending", "running", "done", "failed", "skipped"]


@dataclass(frozen=True)
class Turn:
    """One step of a game. A GM turn has segments; a player turn has a recording."""

    id: int
    session_id: int
    turn_index: int
    speaker_kind: SpeakerKind
    created_at: str
    recording_id: int | None
    outcome: TurnOutcome | None
    text: str | None  # player: the transcript exactly as the game master received it
    asr_words_json: str | None  # player: raw ASR words and timings, the analysis input
    analysis_status: AnalysisStatus | None
    analysis_error: str | None
    pre_record_gap_ms: int | None  # client clock: last GM audio ended -> recorder ready
    replay_count: int
    scene_status: str | None
    gm_raw_json: str | None  # GM: canonical JSON of what was spoken, replayed as history


@dataclass(frozen=True)
class TurnSegment:
    id: int
    turn_id: int
    segment_index: int
    speaker: str
    text: str
    voice: str
    audio_path: str | None  # NULL until synthesised
    duration_ms: int | None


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
