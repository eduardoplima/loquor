"""Conservative occurrence matching and lossless in-memory WAV clips."""

import io
import wave
from pathlib import Path

from loquor.modeb.pipeline import SpokenWord
from loquor.pronunciation.models import AssessmentResult
from loquor.pronunciation.words import assessment_words


def tokens(text: str, language: str = "fr") -> list[str]:
    return [w.casefold().replace("’", "'") for w in assessment_words(text, language)]


def attach_playback(result: AssessmentResult, stored: list[SpokenWord], duration: int) -> None:
    for row in result.words:
        row.playback_start_ms = row.playback_end_ms = None
    language = "fr" if result.target_accent.startswith("fr") else "en"
    def normalize(text: str) -> list[str]:
        return tokens(text, language)
    expected = normalize(" ".join(w.text for w in stored))
    if normalize(result.transcript) != expected or [normalize(w.word) for w in result.words] != [
        [w] for w in expected
    ]:
        return
    # Punctuation is not a spoken neighbor; apostrophes can carry elisions.
    stored = [w for w in stored if normalize(w.text) or any(c in w.text for c in "'’-")]
    groups: list[tuple[int, int, int, int]] = []
    cursor = position = 0
    while cursor < len(stored):
        for end in range(cursor + 1, len(stored) + 1):
            normalized = normalize(" ".join(w.text for w in stored[cursor:end]))
            count = len(normalized)
            if count and normalized == expected[position:position + count]:
                groups.append((cursor, end, position, count))
                cursor, position = end, position + count
                break
            if count > 1:
                return
        else:
            return
    if position != len(expected):
        return
    for first, end, position, count in groups:
        # English assessment splits hyphenated tokens. Their individual audio
        # boundaries cannot be inferred from a single stored span.
        if count != 1:
            continue
        row = result.words[position]
        spans = stored[first:end]
        if any(w.start_ms is None or w.end_ms is None or
               not 0 <= w.start_ms < w.end_ms <= duration for w in spans):
            continue
        start, finish = spans[0].start_ms, spans[-1].end_ms
        assert start is not None and finish is not None
        if any(a.end_ms is not None and b.start_ms is not None and a.end_ms > b.start_ms
               for a, b in zip(spans, spans[1:], strict=False)):
            continue
        left = stored[first - 1].end_ms if first else 0
        right = stored[end].start_ms if end < len(stored) else duration
        if left is None or right is None or left > start or right < finish:
            continue
        row.playback_start_ms = max(0, left, start - 60)
        row.playback_end_ms = min(duration, right, finish + 60)


def wav_duration_ms(path: Path) -> int:
    with wave.open(str(path), "rb") as source:
        return source.getnframes() * 1000 // source.getframerate()


def wav_clip(path: Path, start_ms: int, end_ms: int) -> bytes:
    with wave.open(str(path), "rb") as source:
        rate = source.getframerate()
        start, end = start_ms * rate // 1000, end_ms * rate // 1000
        if start_ms < 0 or end_ms <= start_ms or end_ms * rate > source.getnframes() * 1000:
            raise ValueError("Clip bounds must be within the recording and start before end.")
        if end <= start:
            raise ValueError("Clip must contain at least one sample.")
        source.setpos(start)
        frames = source.readframes(end - start)
        output = io.BytesIO()
        with wave.open(output, "wb") as target:
            target.setparams(source.getparams())
            target.writeframes(frames)
        return output.getvalue()
