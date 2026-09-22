"""Where deferred analysis runs.

A game turn only needs a transcript to continue the story; alignment, clause annotation
and syllable nuclei are for the report. Those jobs go here. There is exactly one worker:
the alignment and annotation models are process singletons and must never be used by two
threads at once, and analysis order does not matter to anyone.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

logger = logging.getLogger(__name__)

Job = Callable[[], None]


class AnalysisQueue(Protocol):
    def submit(self, job: Job) -> None: ...

    def shutdown(self) -> None: ...


class InlineAnalysisQueue:
    """Runs the job before submit returns. For tests and for anything that wants the
    analysis finished by the time the request ends."""

    def submit(self, job: Job) -> None:
        job()

    def shutdown(self) -> None:
        pass


class ThreadAnalysisQueue:
    def __init__(self, name: str = "loquor-analysis") -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)

    def submit(self, job: Job) -> None:
        self._executor.submit(_logged, job)

    def shutdown(self) -> None:
        """Finish what is queued, then stop. Turns left unanalysed by a crash are re-queued
        at the next start, so waiting here is a courtesy, not a guarantee."""
        self._executor.shutdown(wait=True)


def _logged(job: Job) -> None:
    # An executor swallows exceptions into a Future nobody reads. Jobs record their own
    # failure state; this is the net under them.
    try:
        job()
    except Exception:
        logger.exception("analysis job failed")
