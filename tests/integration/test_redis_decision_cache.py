"""The Redis adapter of the ACL cache against a real Redis (decision 27c, phase D)."""

import os
from uuid import uuid4

import pytest

from app.modules.access.domain.ports import DecisionCacheUnavailable
from app.modules.access.domain.rules import ANONYMOUS, AccessRule, Action, Effect, Scope, view_filter
from app.modules.access.infrastructure.decision_cache import (
    ANSWER_TTL_SECONDS,
    GENERATION_KEY,
    PREFIX,
    RedisAccessDecisionCache,
)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(RedisAccessDecisionCache, "_paused_until", 0.0)


@pytest.fixture
def redis_client():
    """A Redis database of its own: use one the stack does not use, e.g. ``redis://localhost:6379/15``."""
    from redis import Redis

    url = os.getenv("REDIS_INTEGRATION_URL")
    if not url:
        pytest.skip("Set REDIS_INTEGRATION_URL to run Redis integration tests")
    client = Redis.from_url(url, decode_responses=True)
    client.flushdb()
    yield client
    client.flushdb()


@pytest.mark.integration
def test_answers_are_stored_with_their_ttl_and_dropped_by_a_new_generation(redis_client) -> None:
    cache = RedisAccessDecisionCache(redis_client)
    access = view_filter([AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(uuid4()))], None)
    generation = cache.generation()

    cache.store_view_filter(generation, "anonymous", access)
    cache.store_decision(generation, "k", False)

    assert cache.view_filter(generation, "anonymous") == access and cache.decision(generation, "k") is False
    keys = redis_client.keys(f"{PREFIX}:*")
    assert len(keys) == 2 and all(0 < redis_client.ttl(key) <= ANSWER_TTL_SECONDS for key in keys)

    cache.forget_all()

    new = cache.generation()
    assert new != generation and redis_client.ttl(GENERATION_KEY) > ANSWER_TTL_SECONDS
    assert cache.view_filter(new, "anonymous") is None and cache.decision(new, "k") is None


@pytest.mark.integration
def test_an_unreachable_redis_is_reported_as_unavailable() -> None:
    from redis import Redis

    cache = RedisAccessDecisionCache(Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2))

    with pytest.raises(DecisionCacheUnavailable):
        cache.generation()
    with pytest.raises(DecisionCacheUnavailable):
        cache.forget_all()
