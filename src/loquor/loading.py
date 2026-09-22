"""One heavy model load at a time, process-wide.

transformers resolves its submodules lazily, and that is not thread-safe: when the game
warmed the ASR model and the voices in two threads at once, one of them failed with
`ImportError: cannot import name 'AutoModelForSpeechSeq2Seq' from 'transformers'`. The app
has several threads that can each trigger a first-time load (request threads, the analysis
worker, the speech worker, the warm-ups), so every such load goes through here. Loads are
rare and the models are cached afterwards; taking turns costs nothing that matters.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

# Re-entrant: a load may itself trigger another one in the same thread.
_LOCK = threading.RLock()


@contextmanager
def heavy_load() -> Iterator[None]:
    with _LOCK:
        yield
