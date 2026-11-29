"""The process's Redis client: volatile storage of decisions 24 and 26."""

from functools import lru_cache

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from config.settings import settings

# Short timeouts: a slow or missing Redis must not slow a request down, the caller falls back to MySQL.
_TIMEOUT_SECONDS = 0.25


@lru_cache(maxsize=1)
def get_redis() -> Redis:
    return Redis.from_url(
        settings.redis_url,
        socket_timeout=_TIMEOUT_SECONDS,
        socket_connect_timeout=_TIMEOUT_SECONDS,
        retry=Retry(NoBackoff(), 0),  # no retries: one failure is enough to fall back
        decode_responses=True,
    )
