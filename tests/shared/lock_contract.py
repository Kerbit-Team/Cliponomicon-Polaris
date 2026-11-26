"""What every DistributedLock adapter must do; run against the fake (unit) and each engine (integration)."""

from collections.abc import Callable
from uuid import uuid4

from app.shared.domain.locks import DistributedLock, LockHandle


def check_distributed_lock_contract(
    make_lock: Callable[[], DistributedLock],
    kill_holder: Callable[[LockHandle], None],
) -> None:
    """``make_lock`` gives a new client of the same database; ``kill_holder`` cuts the holder's connection."""
    name = f"contract-{uuid4()}"
    first, second = make_lock(), make_lock()

    held = first.acquire(name)
    assert held is not None and held.is_held()
    assert second.acquire(name) is None, "a second client must not get a held lock"

    other = second.acquire(f"{name}-other")
    assert other is not None, "different names do not block each other"
    other.release()

    held.release()
    assert not held.is_held()
    held.release()  # twice does nothing

    with second.acquire(name) as taken:
        assert taken.is_held()
        assert first.acquire(name) is None
    assert not taken.is_held()

    victim = first.acquire(name)
    assert victim is not None
    kill_holder(victim)
    assert not victim.is_held(), "a holder whose connection died no longer holds the lock"
    survivor = second.acquire(name)
    assert survivor is not None, "the lock is freed when its holder dies"
    survivor.release()
