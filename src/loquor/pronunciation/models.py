"""Versioned assessment results, independent of either mode's fluency records."""

from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class PhoneAssessment(BaseModel):
    phone: str
    ipa: str
    start_ms: int
    end_ms: int
    score: float = Field(ge=0, le=100)
    error_probability: float = Field(ge=0, le=1)
    gop: float


class WordAssessment(BaseModel):
    position: int
    word: str
    status: Literal["experimental", "not_assessed"] = "not_assessed"
    reason: str | None = None
    score: float | None = Field(default=None, ge=0, le=100)
    start_ms: int | None = None
    end_ms: int | None = None
    playback_start_ms: int | None = None
    playback_end_ms: int | None = None
    phones: list[PhoneAssessment] = Field(default_factory=list)
    expected_phones: list[str] = Field(default_factory=list)
    heard_phones: list[str] = Field(default_factory=list)
    pronunciation_variants: list[str] = Field(default_factory=list)


class AssessmentResult(BaseModel):
    model_version: str
    target_accent: Literal["en-US", "fr-FR"] = "en-US"
    score_kind: Literal["model_prediction", "phoneme_similarity"] = "model_prediction"
    recognized_ipa: str | None = None
    calibration: Literal["experimental"] = "experimental"
    transcript: str
    words: list[WordAssessment]
    caveat: str = (
        "Experimental model estimates, not validated ratings for your voice or TOEFL scores. "
        "The scoring model was trained on children's speech. Word scores average its phoneme "
        "score predictions; error probabilities are not calibrated confidence. "
        "Stress, intonation and pronunciation variants are not fully assessed."
    )


class PronunciationAssessor(Protocol):
    def assess(self, wav_path: Path, transcript: str) -> AssessmentResult: ...


class ModelsUnavailable(RuntimeError):
    """Model setup is missing; requesting assessment must not trigger a download."""
