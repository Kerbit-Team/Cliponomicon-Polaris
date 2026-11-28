"""Ping Redis for the dashboard (step 1.8b): nothing uses it since RQ left, but it stays in the stack."""

from redis import Redis


def redis_problem(url: str) -> str | None:
    """None if Redis answers within two seconds, otherwise the error type."""
    try:
        Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2).ping()
    except Exception as error:
        return type(error).__name__
    return None
