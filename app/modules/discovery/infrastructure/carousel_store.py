"""``CarouselStore`` on Redis (decision 24: volatile data goes to Redis, not MySQL)."""

import json
from datetime import date
from uuid import UUID

from redis import Redis
from redis.exceptions import RedisError

from app.modules.discovery.domain.ports import CarouselStore, CarouselStoreUnavailable

PREFIX = "cliponomicon:discovery:carousel"
# Two days: the selection of yesterday is still there for whoever asks just after midnight in another zone.
TTL_SECONDS = 2 * 24 * 3600


def _key(day: date) -> str:
    return f"{PREFIX}:{day.isoformat()}"


class RedisCarouselStore(CarouselStore):
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    def get(self, day: date) -> list[UUID] | None:
        try:
            value = self.redis.get(_key(day))
        except RedisError as error:
            raise CarouselStoreUnavailable(str(error)) from error
        return [UUID(clip_id) for clip_id in json.loads(value)] if value is not None else None

    def keep(self, day: date, clip_ids: list[UUID]) -> list[UUID]:
        try:
            # NX: the first selection of the day stays, even when the task and a request choose at once.
            if self.redis.set(_key(day), json.dumps([str(clip_id) for clip_id in clip_ids]), nx=True, ex=TTL_SECONDS):
                return clip_ids
            value = self.redis.get(_key(day))
        except RedisError as error:
            raise CarouselStoreUnavailable(str(error)) from error
        return [UUID(clip_id) for clip_id in json.loads(value)] if value is not None else clip_ids
