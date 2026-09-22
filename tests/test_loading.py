"""Heavy model loads take turns. transformers resolves its modules lazily and that is not
thread-safe: two first-time loads in parallel threads made one fail with an ImportError."""

import threading
import time

import pytest

from loquor import loading


def test_heavy_loads_never_overlap() -> None:
    active = 0
    peak = 0
    guard = threading.Lock()

    def load() -> None:
        nonlocal active, peak
        with loading.heavy_load():
            with guard:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with guard:
                active -= 1

    threads = [threading.Thread(target=load) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 1


def test_a_load_may_trigger_another_load_in_the_same_thread() -> None:
    with loading.heavy_load(), loading.heavy_load():  # e.g. a pipeline that loads a tokenizer
        pass


class _SpyLock:
    def __init__(self) -> None:
        self.entered = 0

    def __enter__(self) -> None:
        self.entered += 1

    def __exit__(self, *exc: object) -> None:
        pass


def test_the_asr_model_loads_under_the_shared_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    from functools import lru_cache

    from loquor import asr

    spy = _SpyLock()
    monkeypatch.setattr(loading, "_LOCK", spy)
    monkeypatch.setattr(asr, "_model", lru_cache(maxsize=1)(lambda: object()))
    asr.shared_model()
    assert spy.entered == 1


def test_the_voices_load_under_the_shared_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    from loquor.game import kokoro_tts

    spy = _SpyLock()
    monkeypatch.setattr(loading, "_LOCK", spy)
    built: list[str] = []

    def build(self: object, lang_code: str) -> object:
        built.append(lang_code)
        return lambda *args, **kwargs: []

    monkeypatch.setattr(kokoro_tts.KokoroSynthesizer, "_build_pipeline", build)
    kokoro_tts.KokoroSynthesizer()._load_pipeline("a")
    assert spy.entered == 1 and built == ["a"]
