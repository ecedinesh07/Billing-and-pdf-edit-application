import asyncio
import os
import time

import pytest

from app.core.jobs import JobRunner, ServerBusyError


def _slow_pid(seconds: float) -> int:
    time.sleep(seconds)
    return os.getpid()


@pytest.mark.asyncio
async def test_runs_at_most_max_jobs_at_once():
    runner = JobRunner(max_jobs=2, queue_timeout_seconds=60)
    try:
        await runner.run(_slow_pid, 0)  # start the worker processes before timing
        await asyncio.gather(runner.run(_slow_pid, 0), runner.run(_slow_pid, 0))

        started = time.perf_counter()
        pids = await asyncio.gather(*(runner.run(_slow_pid, 0.5) for _ in range(4)))
        elapsed = time.perf_counter() - started
    finally:
        runner.shutdown()

    # 4 jobs of 0.5 s with 2 slots need two rounds: at least ~1 s, well under 4 jobs in a row (2 s).
    assert 0.95 <= elapsed < 1.9
    assert os.getpid() not in pids  # work ran in worker processes
    assert len(set(pids)) <= 2


@pytest.mark.asyncio
async def test_waiting_job_times_out_as_server_busy():
    runner = JobRunner(max_jobs=1, queue_timeout_seconds=0.2)
    try:
        first = asyncio.create_task(runner.run(_slow_pid, 1.5))
        await asyncio.sleep(0.05)
        with pytest.raises(ServerBusyError):
            await runner.run(_slow_pid, 0)
        await first
        # Slot is free again after the first job finishes.
        assert await runner.run(_slow_pid, 0) > 0
    finally:
        runner.shutdown()
