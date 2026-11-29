"""The daily carousel (B-078, decision 37): the choice, the store, Redis down and the filter on reading."""

import random
from datetime import date
from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.modules.access.public import ANONYMOUS, AccessRule, Action, CheckAccess, Effect, Scope
from app.modules.discovery.application.carousel import DailyCarousel
from app.modules.discovery.domain.carousel import CAROUSEL_SIZE, choose, seeded_for
from app.modules.discovery.domain.events import CarouselSelected
from app.modules.discovery.domain.ports import CarouselStoreUnavailable
from app.modules.discovery.infrastructure.carousel_store import TTL_SECONDS, RedisCarouselStore
from app.modules.discovery.wiring import _VideosPublicClipIds
from app.modules.media.domain.media import VideoProcessingStatus
from tests.factories import make_video
from tests.fakes import FakeAccessRuleRepository, FakeCarouselStore, FakeOutbox, FakeUnitOfWork, FakeVideoRepository

DAY = date(2026, 11, 30)


@pytest.mark.unit
def test_up_to_five_without_repeats_and_fewer_if_there_are_fewer():
    clips = [uuid4() for _ in range(8)]
    chosen = choose(clips + clips[:3], random.Random(1))
    assert len(chosen) == CAROUSEL_SIZE and len(set(chosen)) == CAROUSEL_SIZE and set(chosen) <= set(clips)
    assert sorted(choose(clips[:3], random.Random(1)), key=str) == sorted(clips[:3], key=str)
    assert choose([], random.Random(1)) == []
    assert choose(clips, seeded_for(DAY)) == choose(list(reversed(clips)), seeded_for(DAY))  # same day, same clips


class World:
    def __init__(self) -> None:
        self.videos, self.rules, self.store = FakeVideoRepository(), FakeAccessRuleRepository(), FakeCarouselStore()
        self.day = DAY
        self.carousel = DailyCarousel(
            self.store, _VideosPublicClipIds(self.videos, CheckAccess(self.rules)), lambda: self.day,
            lambda: random.Random(7),
        )

    def clip(self, status=VideoProcessingStatus.READY):
        return self.videos.add(make_video(processing_status=status)).id

    def hide(self, clip_id):
        self.rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip_id)))


@pytest.fixture
def world():
    return World()


@pytest.mark.unit
def test_only_ready_public_clips_are_chosen_and_the_day_keeps_its_choice(world):
    public = {world.clip() for _ in range(3)}
    world.clip(VideoProcessingStatus.PENDING)
    hidden = world.clip()
    world.hide(hidden)

    first = world.carousel.read()
    assert (first.day, set(first.clip_ids)) == (DAY, public)
    world.clip()
    assert world.carousel.read().clip_ids == first.clip_ids  # kept until the next day
    world.day = date(2026, 12, 1)
    assert len(world.carousel.read().clip_ids) == 4


@pytest.mark.unit
def test_reading_drops_clips_no_longer_public_without_choosing_again(world):
    clips = [world.clip() for _ in range(3)]
    world.carousel.read()
    world.hide(clips[0])
    world.videos.videos.pop(clips[1])
    world.clip()

    assert world.carousel.read().clip_ids == [clips[2]]
    assert set(world.store.days[DAY]) == set(clips)  # the stored choice is not changed


@pytest.mark.unit
def test_a_lost_key_is_chosen_again_and_redis_down_gives_the_seeded_choice(world):
    for _ in range(8):
        world.clip()
    world.carousel.read()
    world.store.days.clear()
    assert len(world.carousel.read().clip_ids) == 5 and DAY in world.store.days

    world.store.down = True
    seeded = world.carousel.read().clip_ids
    assert seeded == world.carousel.read().clip_ids == choose(list(world.videos.videos), seeded_for(DAY))


@pytest.mark.unit
def test_the_daily_task_keeps_and_announces_the_choice_and_agrees_with_an_earlier_request(world):
    for _ in range(8):
        world.clip()
    earlier = world.carousel.read()  # a request just after midnight chose first
    outbox, uow = FakeOutbox(), FakeUnitOfWork()

    selected = world.carousel.select(outbox, uow)

    assert selected.clip_ids == earlier.clip_ids
    assert outbox.messages == [CarouselSelected(day=DAY, clip_ids=earlier.clip_ids)] and uow.commits == 1


@pytest.mark.unit
def test_with_no_public_clips_the_carousel_is_empty(world):
    world.clip(VideoProcessingStatus.FAILED)
    assert world.carousel.read().clip_ids == []


class MiniRedis:
    def __init__(self, fail=False) -> None:
        self.data, self.ttl, self.fail = {}, {}, fail

    def get(self, key):
        if self.fail:
            raise RedisConnectionError("down")
        return self.data.get(key)

    def set(self, key, value, nx=False, ex=None):
        if self.fail:
            raise RedisConnectionError("down")
        if nx and key in self.data:
            return None
        self.data[key], self.ttl[key] = value, ex
        return True


@pytest.mark.unit
def test_the_redis_store_keeps_the_first_selection_for_two_days():
    redis = MiniRedis()
    store = RedisCarouselStore(redis)
    first, second = [uuid4()], [uuid4()]

    assert store.get(DAY) is None
    assert store.keep(DAY, first) == first
    assert store.keep(DAY, second) == first and store.get(DAY) == first
    assert redis.ttl == {"cliponomicon:discovery:carousel:2026-11-30": TTL_SECONDS}
    with pytest.raises(CarouselStoreUnavailable):
        RedisCarouselStore(MiniRedis(fail=True)).get(DAY)
    with pytest.raises(CarouselStoreUnavailable):
        RedisCarouselStore(MiniRedis(fail=True)).keep(DAY, first)
