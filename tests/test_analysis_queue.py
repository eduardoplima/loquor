"""Deferred analysis runs on exactly one worker, so model singletons are never shared."""

import threading

from loquor.analysis_queue import InlineAnalysisQueue, Job, ThreadAnalysisQueue


def test_inline_queue_runs_the_job_before_submit_returns() -> None:
    ran: list[int] = []
    InlineAnalysisQueue().submit(lambda: ran.append(1))
    assert ran == [1]


def test_thread_queue_runs_jobs_off_the_calling_thread_in_order() -> None:
    queue = ThreadAnalysisQueue()
    seen: list[tuple[int, str]] = []

    def record(n: int) -> Job:
        return lambda: seen.append((n, threading.current_thread().name))

    for n in range(5):
        queue.submit(record(n))
    queue.shutdown()
    assert [n for n, _ in seen] == [0, 1, 2, 3, 4]
    assert {name for _, name in seen} == {"loquor-analysis_0"}
    assert threading.current_thread().name != "loquor-analysis_0"


def test_thread_queue_never_runs_two_jobs_at_once() -> None:
    queue = ThreadAnalysisQueue()
    active = 0
    peak = 0
    lock = threading.Lock()

    def job() -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        threading.Event().wait(0.01)
        with lock:
            active -= 1

    for _ in range(8):
        queue.submit(job)
    queue.shutdown()
    assert peak == 1


def test_a_failing_job_does_not_stop_the_queue() -> None:
    queue = ThreadAnalysisQueue()
    ran: list[str] = []

    def boom() -> None:
        raise RuntimeError("analysis failed")

    queue.submit(boom)
    queue.submit(lambda: ran.append("after"))
    queue.shutdown()
    assert ran == ["after"]


def test_shutdown_waits_for_queued_jobs() -> None:
    queue = ThreadAnalysisQueue()
    ran: list[int] = []

    def slow(n: int) -> Job:
        def job() -> None:
            threading.Event().wait(0.01)
            ran.append(n)

        return job

    for n in range(3):
        queue.submit(slow(n))
    queue.shutdown()
    assert ran == [0, 1, 2]
