"""Reference audio for individual words, in the same narrator voice that reads whole lines."""

import hashlib
import re
import uuid
from pathlib import Path

from loquor.game.tts import SpeechSynthesizer, TTSUnavailable
from loquor.models import Language, VoiceSlot

REFERENCE_VOICE: VoiceSlot = "narrator"


def reference_audio(
    tts: SpeechSynthesizer, word: str, language: Language, cache_dir: Path
) -> bytes:
    """One word as a WAV file, synthesised once per (engine, voice, language, word) and kept
    in `cache_dir`. ValueError for anything but a single word; TTSUnavailable when the engine
    cannot speak."""
    if len(word) > 100 or not re.fullmatch(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", word):
        raise ValueError("Choose a single complete word, including any apostrophe or hyphen.")
    reason = tts.unavailable_reason()
    if reason is not None:
        raise TTSUnavailable(reason)
    word = word.replace("’", "'")
    voice = tts.voice_name(REFERENCE_VOICE, language)
    # hashed: the word is user input, and a fallback engine's name is a whole sentence
    key = hashlib.sha1(
        "\x00".join((tts.engine, voice, language, word)).encode()
    ).hexdigest()[:20]
    cached = cache_dir / f"{key}.wav"
    if not cached.exists():
        audio = tts.synthesize(word, REFERENCE_VOICE, language)
        cache_dir.mkdir(parents=True, exist_ok=True)
        partial = cached.with_name(f"{cached.name}.{uuid.uuid4().hex}.part")
        partial.write_bytes(audio)
        partial.replace(cached)  # a reader never sees half a file
    return cached.read_bytes()
