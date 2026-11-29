"""``TrackViews`` (B-070): what is checked before a view or a mark is written."""

from datetime import datetime
from uuid import uuid4

import pytest

from app.modules.access.public import Action, ClipFacts
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError
from app.modules.interactions.application.views import TrackViews
from app.modules.interactions.domain.views import ViewOrigin
from app.shared.domain.actor import Actor, Role
from tests.factories import make_video
from tests.fakes import FakeClock, FakeUnitOfWork, FakeVideoRepository, FakeViewRepository

NOW = datetime(2026, 11, 29, 12, 0, 0)
me = Actor(id=uuid4(), role=Role.USER, name="me")


class Lookup:
    def __init__(self, videos: FakeVideoRepository) -> None:
        self.videos = videos

    def facts(self, video_id):
        video = self.videos.get_by_id(video_id)
        return ClipFacts(id=video.id, owner_id=video.owner_id) if video else None


class Allow:
    """Lets ``actor`` see every clip but ``hidden``."""

    def __init__(self, hidden=None) -> None:
        self.hidden = hidden

    def can(self, actor, action, clip) -> bool:
        return action == Action.VIEW and clip.id != self.hidden

    def view_filter(self, actor):
        hidden = self.hidden

        class Filter:
            def admits(self, clip) -> bool:
                return clip.id != hidden

        return Filter()


def _world(hidden=None):
    videos, uow = FakeVideoRepository(), FakeUnitOfWork()
    clip = videos.add(make_video())
    views = FakeViewRepository(videos)
    return clip, views, uow, TrackViews(Lookup(videos), views, uow, Allow(hidden), FakeClock(NOW))


@pytest.mark.unit
def test_an_anonymous_view_is_checked_but_not_written() -> None:
    clip, views, uow, track = _world()

    track.record(clip.id, None, ViewOrigin.DIRECT, "tv")

    assert views.views == {} and uow.commits == 0
    with pytest.raises(ClipNotFoundError):
        track.record(uuid4(), None, ViewOrigin.DIRECT, None)  # a bad clip fails even without a session


@pytest.mark.unit
def test_a_blank_device_is_kept_as_none_and_a_hidden_clip_is_refused() -> None:
    clip, views, uow, track = _world()
    track.record(clip.id, me, ViewOrigin.SEARCH, "   ")
    assert views.get(clip.id, me.id).last_device is None and uow.commits == 1

    track.check_access = Allow(clip.id)
    with pytest.raises(ClipNotVisibleError):
        track.mark(clip.id, me)


@pytest.mark.unit
def test_unmarking_needs_only_that_the_clip_exists() -> None:
    clip, views, _, track = _world()
    track.mark(clip.id, me)
    track.check_access = Allow(clip.id)  # the ACL now hides it

    track.unmark(clip.id, me)

    assert views.get(clip.id, me.id).seen is False
    with pytest.raises(ClipNotFoundError):
        track.unmark(uuid4(), me)


@pytest.mark.unit
def test_marking_many_counts_repeated_ids_once() -> None:
    clip, _, _, track = _world()

    result = track.mark_many(me, [clip.id, clip.id, uuid4()])

    assert (result.marked, result.skipped) == (1, 1)
