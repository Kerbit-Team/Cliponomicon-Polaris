"""The pool with real processes: slower than the rest (each child imports the app), still without services."""

import functools
import os
import signal
import time
from pathlib import Path

import pytest

from app.shared.infrastructure.workers.process_pool import ProcessWorkerPool
from tests.shared.pool_targets import job_like


def _wait_for(condition, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting")
        time.sleep(0.05)


def _pool(folder: Path, work_seconds: float = 0) -> ProcessWorkerPool:
    return ProcessWorkerPool(functools.partial(job_like, str(folder), work_seconds), nice=lambda: 5)


def _noted(folder: Path, number: int, moment: str) -> bool:
    return (folder / f"{number}.{moment}").exists()


@pytest.mark.unit
def test_children_start_low_priority_and_a_dead_one_is_noticed(tmp_path) -> None:
    pool = _pool(tmp_path)
    try:
        pool.grow(2)
        _wait_for(lambda: _noted(tmp_path, 1, "started") and _noted(tmp_path, 2, "started"))
        assert pool.size() == 2
        assert int((tmp_path / "1.nice").read_text()) == min(os.nice(0) + 5, 19)

        os.kill(pool.pids()[0], signal.SIGKILL)
        died = []
        _wait_for(lambda: died.append(pool.reap()) or sum(died) == 1)

        assert pool.size() == 1
    finally:
        pool.stop(5)


@pytest.mark.unit
def test_a_child_asked_to_stop_finishes_its_job_and_is_not_counted_as_dead(tmp_path) -> None:
    pool = _pool(tmp_path, work_seconds=0.2)
    try:
        pool.grow(2)
        _wait_for(lambda: _noted(tmp_path, 2, "started"))

        pool.shrink(1)

        assert pool.size() == 1  # at once, even while it finishes
        _wait_for(lambda: _noted(tmp_path, 2, "finished"))
        _wait_for(lambda: pool.reap() == 0 and len(pool.pids()) == 1)
        assert not _noted(tmp_path, 1, "finished")
    finally:
        pool.stop(5)


@pytest.mark.unit
def test_shutdown_waits_for_jobs_that_end_in_time(tmp_path) -> None:
    pool = _pool(tmp_path, work_seconds=0.3)
    pool.grow(2)
    _wait_for(lambda: _noted(tmp_path, 1, "started") and _noted(tmp_path, 2, "started"))

    pool.stop(grace_seconds=10)

    assert all(_noted(tmp_path, number, "finished") for number in (1, 2))
    assert not any(_noted(tmp_path, number, "aborted") for number in (1, 2))
    assert pool.size() == 0 and pool.pids() == []


@pytest.mark.unit
def test_shutdown_cuts_jobs_that_outlast_the_grace_time(tmp_path) -> None:
    pool = _pool(tmp_path, work_seconds=60)
    pool.grow(1)
    _wait_for(lambda: _noted(tmp_path, 1, "started"))
    started = time.monotonic()

    pool.stop(grace_seconds=0.3)

    assert _noted(tmp_path, 1, "aborted") and not _noted(tmp_path, 1, "finished")
    assert time.monotonic() - started < 10


@pytest.mark.unit
def test_the_pool_counts_the_children_running_a_job(tmp_path) -> None:
    pool = _pool(tmp_path)
    try:
        pool.grow(2)
        _wait_for(lambda: _noted(tmp_path, 1, "started") and _noted(tmp_path, 2, "started"))
        assert pool.busy() == 0

        (tmp_path / "2.work").touch()

        _wait_for(lambda: pool.busy() == 1)
    finally:
        pool.stop(5)
