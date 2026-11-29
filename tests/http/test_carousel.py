"""``GET /carousel`` (B-078): today's clips without a session, each as in ``/videos``, filtered on reading."""

import pytest

from app.modules.access.public import ANONYMOUS, AccessRule, Action, Effect, Scope, Subject
from app.modules.accounts.wiring import get_current_user, get_optional_current_user
from app.modules.discovery.wiring import get_carousel_store
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.videos.wiring import get_video_repository
from tests.fakes import FakeCarouselStore


@pytest.fixture
def store(app, video_repository):
    store = FakeCarouselStore()
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_carousel_store] = lambda: store
    return store


def _as(app, user) -> None:
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user


def _ready(video_repository, video_factory, **kwargs):
    return video_repository.add(video_factory(processing_status=VideoProcessingStatus.READY, **kwargs))


@pytest.mark.http
def test_anyone_reads_todays_clips_in_their_order(app, client, store, video_repository, video_factory):
    clips = [_ready(video_repository, video_factory, title=f"c{i}") for i in range(7)]
    video_repository.add(video_factory(processing_status=VideoProcessingStatus.PENDING))
    _as(app, None)

    first = client.get("/carousel").json()
    [(day, chosen)] = store.days.items()
    assert first["date"] == day.isoformat()
    assert [item["id"] for item in first["items"]] == [str(clip_id) for clip_id in chosen] and len(chosen) == 5
    assert set(chosen) <= {clip.id for clip in clips}
    item = first["items"][0]
    assert (item["seen"], item["is_favorite"], item["thumbnail_url"] is None) == (None, False, True)
    assert client.get("/carousel").json() == first


@pytest.mark.http
def test_hidden_clips_drop_out_and_a_rule_naming_the_user_too(app, client, store, video_repository, video_factory,
                                                               access_rules, user_factory):
    clips = [_ready(video_repository, video_factory) for _ in range(3)]
    viewer = user_factory()
    _as(app, viewer)
    assert len(client.get("/carousel").json()["items"]) == 3
    assert all(item["seen"] is False for item in client.get("/carousel").json()["items"])

    access_rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clips[0].id)))
    access_rules.add(AccessRule(Subject.user(viewer.id), Effect.BLOCK, Action.VIEW, Scope.clip(clips[1].id)))

    assert [item["id"] for item in client.get("/carousel").json()["items"]] == [str(clips[2].id)]


@pytest.mark.http
def test_without_redis_the_carousel_still_answers_the_same_all_day(app, client, store, video_repository, video_factory):
    for _ in range(8):
        _ready(video_repository, video_factory)
    store.down = True
    _as(app, None)

    first = client.get("/carousel").json()
    assert len(first["items"]) == 5 and client.get("/carousel").json() == first


@pytest.mark.http
def test_no_public_clips_give_an_empty_carousel(app, client, store):
    _as(app, None)
    assert client.get("/carousel").json()["items"] == []
