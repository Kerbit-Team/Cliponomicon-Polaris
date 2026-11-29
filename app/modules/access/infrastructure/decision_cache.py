"""``AccessDecisionCache`` on Redis (decision 27c, phase D)."""

import json
import time
from collections.abc import Callable
from uuid import UUID

from redis import Redis
from redis.exceptions import RedisError

from app.modules.access.domain.ports import AccessDecisionCache, DecisionCacheUnavailable
from app.modules.access.domain.rules import Scope, ScopeType, ViewFilter

PREFIX = "cliponomicon:access"
GENERATION_KEY = f"{PREFIX}:generation"
# Decision 27c: every answer expires after 5 minutes, whatever happens to the rules.
ANSWER_TTL_SECONDS = 300
# The generation outlives every answer; when it expires it restarts, and answers of the old ones are long gone.
GENERATION_TTL_SECONDS = 24 * 3600
# After a failure Redis is not tried again for a while: a missing host can take seconds to fail (DNS),
# and every request would pay it several times.
PAUSE_AFTER_FAILURE_SECONDS = 30

_SCOPE_SETS = ("named_allowed", "named_blocked", "group_allowed", "group_blocked")
_CLIP_SETS = ("allowed_clips", "blocked_clips")


def encode_filter(access: ViewFilter) -> str:
    data = {
        "owner_id": str(access.owner_id) if access.owner_id else None,
        "everything": access.everything,
        "instance_allows": access.instance_allows,
    }
    data |= {name: sorted(map(str, getattr(access, name))) for name in _CLIP_SETS}
    data |= {name: sorted(f"{s.type.value}:{s.id or ''}" for s in getattr(access, name)) for name in _SCOPE_SETS}
    return json.dumps(data)


def decode_filter(raw: str) -> ViewFilter:
    data = json.loads(raw)

    def scope(text: str) -> Scope:
        kind, _, value = text.partition(":")
        return Scope(ScopeType(kind), UUID(value) if value else None)

    return ViewFilter(
        owner_id=UUID(data["owner_id"]) if data["owner_id"] else None,
        everything=data["everything"],
        instance_allows=data["instance_allows"],
        **{name: frozenset(UUID(value) for value in data[name]) for name in _CLIP_SETS},
        **{name: frozenset(scope(value) for value in data[name]) for name in _SCOPE_SETS},
    )


class RedisAccessDecisionCache(AccessDecisionCache):
    """Answers under ``cliponomicon:access:<kind>:<generation>:<key>``.

    Why it exists:
        «Forget all» must be one cheap step, whatever the number of answers:
        it increments the generation, and answers of older generations are
        never read again and expire on their own. Every Redis error becomes
        ``DecisionCacheUnavailable``, so the caller decides from MySQL. After a
        failure it does not try Redis again for ``PAUSE_AFTER_FAILURE_SECONDS``.
    """

    # Shared by every instance of the process: the adapter is built per request.
    _paused_until = 0.0

    def __init__(self, redis: Redis, clock: Callable[[], float] = time.monotonic) -> None:
        self.redis = redis
        self.clock = clock

    def generation(self):
        return self._call(lambda: self.redis.get(GENERATION_KEY) or "0")

    def view_filter(self, generation, actor_key):
        raw = self._get(f"{PREFIX}:filter:{generation}:{actor_key}")
        if raw is None:
            return None
        try:
            return decode_filter(raw)
        except (ValueError, KeyError, TypeError):
            # Written by another version of the code (a deploy changed the format): a miss, not an error.
            return None

    def store_view_filter(self, generation, actor_key, access):
        self._set(f"{PREFIX}:filter:{generation}:{actor_key}", encode_filter(access))

    def decision(self, generation, key):
        raw = self._get(f"{PREFIX}:can:{generation}:{key}")
        return None if raw is None else raw == "1"

    def store_decision(self, generation, key, allowed):
        self._set(f"{PREFIX}:can:{generation}:{key}", "1" if allowed else "0")

    def forget_all(self):
        # Tried even during a pause: a flush that may work is worth a wait, a stale answer is not.
        def flush():
            pipe = self.redis.pipeline()
            pipe.incr(GENERATION_KEY)
            pipe.expire(GENERATION_KEY, GENERATION_TTL_SECONDS)
            pipe.execute()

        self._call(flush, during_pause=True)

    def _get(self, key: str) -> str | None:
        return self._call(lambda: self.redis.get(key))

    def _set(self, key: str, value: str) -> None:
        self._call(lambda: self.redis.set(key, value, ex=ANSWER_TTL_SECONDS))

    def _call(self, operation, during_pause: bool = False):
        cls = type(self)
        if not during_pause and self.clock() < cls._paused_until:
            raise DecisionCacheUnavailable("paused after a recent failure")
        try:
            return operation()
        except (RedisError, OSError) as error:
            cls._paused_until = self.clock() + PAUSE_AFTER_FAILURE_SECONDS
            raise DecisionCacheUnavailable(str(error)) from error
