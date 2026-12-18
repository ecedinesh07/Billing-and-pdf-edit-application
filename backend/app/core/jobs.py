"""Limit heavy processing to `max_concurrent_jobs` at the same time.

Heavy work (PDF analysis, OCR, page rendering, export) runs in a pool of worker
processes, not threads: PyMuPDF is not thread-safe, and running it on the event
loop would block every other request. At most `max_concurrent_jobs` jobs run at
once; further jobs wait in a queue. A job that waits longer than
`job_queue_timeout_seconds` raises ServerBusyError (the API answers 503).
"""

from __future__ import annotations

import asyncio
import functools
import logging
import multiprocessing
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from typing import Any, TypeVar
from uuid import UUID

from app.core.config import get_settings

T = TypeVar("T")
logger = logging.getLogger(__name__)


class ServerBusyError(RuntimeError):
    """All processing slots stayed busy for longer than the queue timeout."""


class JobRunner:
    def __init__(self, max_jobs: int, queue_timeout_seconds: float) -> None:
        self.max_jobs = max(1, int(max_jobs))
        self.queue_timeout_seconds = queue_timeout_seconds
        self._semaphore = asyncio.Semaphore(self.max_jobs)
        self._pool: ProcessPoolExecutor | None = None
        self._busy_documents: Counter[UUID] = Counter()

    def _get_pool(self) -> ProcessPoolExecutor:
        if self._pool is None:
            # spawn: same behaviour on Windows and Linux, and no fork of a process that has threads.
            self._pool = ProcessPoolExecutor(
                max_workers=self.max_jobs,
                mp_context=multiprocessing.get_context("spawn"),
            )
        return self._pool

    async def run(self, fn: Callable[..., T], *args: Any) -> T:
        """Run fn(*args) in a worker process once a slot is free.

        fn must be a module-level function, and its arguments and result must be picklable.
        """
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=self.queue_timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise ServerBusyError("Server is busy processing other documents. Please try again shortly.") from exc

        loop = asyncio.get_running_loop()
        try:
            future = self._get_pool().submit(functools.partial(fn, *args))
        except BaseException:
            self._semaphore.release()
            raise
        # Free the slot only when the worker has actually finished, even if the request was cancelled.
        future.add_done_callback(lambda _: loop.call_soon_threadsafe(self._semaphore.release))
        try:
            return await asyncio.wrap_future(future)
        except BrokenProcessPool as exc:
            # A worker died (for example out of memory). Start a fresh pool for the next job.
            self._pool = None
            raise RuntimeError("Processing worker stopped unexpectedly") from exc

    async def prewarm(self) -> None:
        """Start every worker process and load the OCR models in each.

        Submitting max_jobs tasks at once makes the pool start max_jobs processes.
        Runs outside the slot limit: the pool itself never runs more than max_jobs.
        """
        from app.workers import tasks

        pool = self._get_pool()
        futures = [asyncio.wrap_future(pool.submit(tasks.warm_up)) for _ in range(self.max_jobs)]
        results = await asyncio.gather(*futures, return_exceptions=True)
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors:
            logger.warning("Worker warm-up failed: %s", errors[0])
        else:
            logger.info("Warmed up %d worker process(es)", len(set(results)))

    @contextmanager
    def document_busy(self, document_id: UUID) -> Iterator[None]:
        """Mark a document as being processed so the cleanup job leaves it alone."""
        self._busy_documents[document_id] += 1
        try:
            yield
        finally:
            self._busy_documents[document_id] -= 1
            if self._busy_documents[document_id] <= 0:
                del self._busy_documents[document_id]

    def is_busy(self, document_id: UUID) -> bool:
        return self._busy_documents.get(document_id, 0) > 0

    def shutdown(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None


_runner: JobRunner | None = None


def get_job_runner() -> JobRunner:
    global _runner
    if _runner is None:
        settings = get_settings()
        _runner = JobRunner(settings.max_concurrent_jobs, settings.job_queue_timeout_seconds)
    return _runner


def shutdown_job_runner() -> None:
    global _runner
    if _runner is not None:
        _runner.shutdown()
        _runner = None
