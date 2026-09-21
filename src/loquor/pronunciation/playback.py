"""Offline reference audio for individual words, using the installed eSpeak NG voice."""

import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from loquor.models import Language
from loquor.pronunciation.models import ModelsUnavailable


def pronounce_word(word: str, language: Language) -> bytes:
    if len(word) > 100 or not re.fullmatch(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", word):
        raise ValueError("Choose a single complete word, including any apostrophe or hyphen.")
    binary = shutil.which("espeak-ng")
    if binary is None:
        raise ModelsUnavailable("Word playback requires eSpeak NG: brew install espeak-ng "
                                "(macOS) or apt install espeak-ng (Linux).")
    with TemporaryDirectory(prefix="loquor-word-") as directory:
        path = Path(directory) / "word.wav"
        try:
            subprocess.run(
                [binary, "-v", "fr-fr" if language == "fr" else "en-us", "-s", "140",
                 "-w", str(path), "--", word.replace("’", "'")],
                check=True, capture_output=True, timeout=10,
            )
            return path.read_bytes()
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("Reference pronunciation audio could not be generated.") from exc
