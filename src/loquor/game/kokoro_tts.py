"""Kokoro-82M voices, on this machine, from local files only.

Verified against kokoro 0.9.4 with inspect: KModel(repo_id, config=<path>, model=<path>)
downloads nothing when both paths are given and loads weights with weights_only=True; a voice
argument ending in .pt is read from disk instead of the hub; KPipeline accepts a KModel
instance, so every language shares one set of weights. Runs on CPU: measured about 1 s for a
15-word line, and MPS only helps when line lengths repeat (it is also where ASR runs).
"""

import io
import re
import threading
import wave
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import numpy as np

from loquor.game.tts import TTSUnavailable
from loquor.game.tts_assets import CONFIG, DOWNLOAD_HINT, REPO, WEIGHTS, missing_assets, model_dir
from loquor.loading import heavy_load
from loquor.models import Language, VoiceSlot

SAMPLE_RATE = 24_000
ESPEAK_DATA_PATH_LIMIT = 150  # the bundled espeak library fails somewhere past 160 characters

# slot -> (Kokoro language code, voice). A voice must go through the pipeline of its own
# accent: 'a' American, 'b' British, 'f' French. Kokoro has exactly one French voice, so in
# French every speaker shares it and the name on screen tells them apart.
VOICES: dict[Language, dict[VoiceSlot, tuple[str, str]]] = {
    "en": {
        "narrator": ("b", "bm_george"),
        "female_1": ("a", "af_heart"),
        "female_2": ("b", "bf_emma"),
        "male_1": ("a", "am_michael"),
        "male_2": ("b", "bm_fable"),
    },
    "fr": {slot: ("f", "ff_siwis")
           for slot in ("narrator", "female_1", "female_2", "male_1", "male_2")},
}
# Kokoro chunks long English text itself. For espeak-based languages it does not, and warns
# that long text may be truncated, so those are fed one sentence at a time.
SELF_CHUNKING = {"a", "b"}
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")

Pipeline = Callable[..., Iterable[Any]]
PipelineFactory = Callable[[str], Pipeline]


def _espeak_data_path() -> str:
    import espeakng_loader

    return str(espeakng_loader.get_data_path())


class KokoroSynthesizer:
    engine = "kokoro"

    def __init__(
        self,
        root: Path | None = None,
        speed: float = 1.0,
        pipeline_factory: PipelineFactory | None = None,
        espeak_data_path: Callable[[], str] = _espeak_data_path,
    ) -> None:
        self.root = root if root is not None else model_dir()
        self.speed = speed
        self._factory = pipeline_factory or self._load_pipeline
        self._espeak_data_path = espeak_data_path
        self._pipelines: dict[str, Pipeline] = {}
        self._model: Any = None
        self._lock = threading.Lock()  # one model: loading and synthesis take turns

    def unavailable_reason(self) -> str | None:
        missing = missing_assets(self.root)
        if missing:
            count = len(missing)
            return f"Kokoro voices are not installed ({count} files missing). {DOWNLOAD_HINT}"
        try:
            data_path = self._espeak_data_path()
        except ImportError:
            return "The kokoro package is not installed. Run: uv sync"
        if len(data_path) > ESPEAK_DATA_PATH_LIMIT:
            return (
                f"Kokoro's espeak data path is {len(data_path)} characters long and the library "
                f"fails past about 160: move the project to a shorter path ({data_path})."
            )
        return None

    def voice_name(self, voice_slot: VoiceSlot, language: Language) -> str:
        return VOICES[language][voice_slot][1]

    def warm_up(self, language: Language) -> None:
        """Build the pipelines a game in this language will use, before the first line."""
        with self._lock:
            for lang_code in sorted({code for code, _ in VOICES[language].values()}):
                self._pipeline(lang_code)

    def synthesize(self, text: str, voice_slot: VoiceSlot, language: Language) -> bytes:
        if not text.strip():
            raise ValueError("nothing to say")
        reason = self.unavailable_reason()
        if reason is not None:
            raise TTSUnavailable(reason)
        lang_code, voice = VOICES[language][voice_slot]
        voice_file = str(self.root / "voices" / f"{voice}.pt")  # a .pt path is read locally
        pieces = [text.strip()] if lang_code in SELF_CHUNKING else _SENTENCE_END.split(text.strip())
        with self._lock:
            pipeline = self._pipeline(lang_code)
            chunks = [
                np.asarray(result.audio, dtype=np.float32)
                for piece in pieces
                for result in pipeline(piece, voice=voice_file, speed=self.speed)
            ]
        return _wav(np.concatenate(chunks))

    def _pipeline(self, lang_code: str) -> Pipeline:
        if lang_code not in self._pipelines:
            self._pipelines[lang_code] = self._factory(lang_code)
        return self._pipelines[lang_code]

    def _load_pipeline(self, lang_code: str) -> Pipeline:
        with heavy_load():
            return self._build_pipeline(lang_code)

    def _build_pipeline(self, lang_code: str) -> Pipeline:
        from kokoro import KModel, KPipeline

        if self._model is None:
            self._model = KModel(
                repo_id=REPO, config=str(self.root / CONFIG), model=str(self.root / WEIGHTS)
            ).to("cpu").eval()
        pipeline: Pipeline = KPipeline(lang_code=lang_code, repo_id=REPO, model=self._model)
        return pipeline


def _wav(samples: np.ndarray) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).round().astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()
