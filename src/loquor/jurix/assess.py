"""Run the app's English assessor with the JURIX lexicon, without changing it for anyone else."""

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol, runtime_checkable

from loquor.pronunciation.models import AssessmentResult, PronunciationAssessor


@runtime_checkable
class LexiconAssessor(Protocol):
    """What `LocalPronunciationAssessor` offers beyond `PronunciationAssessor`."""

    def assess_with_lexicon(
        self, wav_path: Path, transcript: str, extra: Mapping[str, list[list[str]]]
    ) -> AssessmentResult: ...


def assess_item(
    assessor: PronunciationAssessor,
    wav_path: Path,
    spoken: str,
    lexicon: Mapping[str, list[list[str]]],
) -> AssessmentResult:
    """Pass `lexicon` for this call when the assessor takes one; a plain assessor (the test
    fakes) just assesses the text."""
    if isinstance(assessor, LexiconAssessor):
        return assessor.assess_with_lexicon(wav_path, spoken, lexicon)
    return assessor.assess(wav_path, spoken)
