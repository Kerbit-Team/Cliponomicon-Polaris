"""Clipper profiles (B-073, decision 35): the recount, the rebuild, the public answers and the star clip."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.access.public import ANONYMOUS, AccessRule, Action, CheckAccess, Effect, INSTANCE, Scope
from app.modules.clippers.application.profiles import (
    ClipperNotFoundError,
    ClipperQueries,
    RefreshClippers,
    StarClip,
    StarClipNotAllowedError,
    StarClipNotFoundError,
)
from app.modules.clippers.domain.profiles import PublicClip, summarize
from app.modules.clippers.wiring import _VideosClipCards, _VideosPublicClips
from app.modules.videos.public import VideoProcessingStatus
from app.shared.domain.actor import Actor, Role
from tests.factories import make_video, make_video_category
from tests.fakes import (
    FakeAccessRuleRepository,
    FakeCategoryNames,
    FakeClipperProfileRepository,
    FakeClipperUsers,
    FakeUnitOfWork,
    FakeVideoRepository,
)

T0 = datetime(2026, 11, 1)


def _clip(*categories, days=0):
    return PublicClip(uuid4(), uuid4(), T0 + timedelta(days=days), frozenset(categories))


@pytest.mark.unit
def test_the_star_category_has_most_clips_and_a_tie_goes_to_the_newest():
    a, b = uuid4(), uuid4()
    assert summarize([]).clip_count == 0 and summarize([]).star_category_id is None
    most = summarize([_clip(a, days=1), _clip(a, days=2), _clip(b, days=3)])
    assert (most.clip_count, most.star_category_id, most.last_clip_at) == (3, a, T0 + timedelta(days=3))
    tie = summarize([_clip(a, days=1), _clip(b, days=2)])
    assert tie.star_category_id == b  # the category of the most recent clip
    assert summarize([_clip(days=1)]).star_category_id is None  # a clip without categories counts, no star


class World:
    def __init__(self) -> None:
        self.owner, self.other = uuid4(), uuid4()
        self.videos = FakeVideoRepository()
        self.rules = FakeAccessRuleRepository()
        self.profiles = FakeClipperProfileRepository()
        self.users = FakeClipperUsers({self.owner: ("ana", "Ana", b"\x89PNG"), self.other: ("bea", None, None)})
        self.categories = FakeCategoryNames()
        self.uow = FakeUnitOfWork()
        check = CheckAccess(self.rules)
        self.clips = _VideosPublicClips(self.videos, check)
        self.refresh = RefreshClippers(self.profiles, self.clips, self.users, self.uow)
        self.queries = ClipperQueries(self.profiles, self.users, self.categories, _VideosClipCards(self.videos, check))
        self.star = StarClip(self.refresh, self.profiles, self.clips, self.uow)

    def clip(self, owner=None, status=VideoProcessingStatus.READY, categories=(), days=0):
        return self.videos.add(
            make_video(
                owner_id=owner or self.owner, processing_status=status, category_ids=[category.id for category in categories],
                created_at=T0 + timedelta(days=days), thumbnail_path="thumbnails/x.jpg",
            )
        )

    def hide(self, scope):
        self.rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, scope))


@pytest.fixture
def world():
    return World()


@pytest.mark.unit
def test_only_ready_clips_anonymous_visitors_may_see_count(world):
    games = make_video_category(name="Juegos")
    world.categories.by_id[games.id] = "Juegos"
    world.clip(categories=[games], days=1)
    world.clip(status=VideoProcessingStatus.PENDING, categories=[games])
    world.clip(status=VideoProcessingStatus.FAILED)
    hidden = world.clip(days=5)
    world.hide(Scope.clip(hidden.id))

    profile = world.refresh.refresh(user_id=world.owner)

    assert (profile.clip_count, profile.star_category_id, profile.last_clip_at) == (1, games.id, T0 + timedelta(days=1))
    view = world.queries.get(world.owner)
    assert (view.username, view.has_avatar, view.star_category.name) == ("ana", True, "Juegos")
    assert world.uow.commits == 1


@pytest.mark.unit
def test_without_public_clips_the_profile_hides_and_comes_back(world):
    clip = world.clip()
    world.refresh.refresh(clip_id=clip.id)  # the owner comes from the clip
    assert world.queries.list(None, 20, 0).total == 1

    world.videos.videos.pop(clip.id)
    world.refresh.refresh(user_id=world.owner)
    with pytest.raises(ClipperNotFoundError):
        world.queries.get(world.owner)
    assert world.queries.list(None, 20, 0).total == 0 and world.owner in world.profiles.profiles  # kept, hidden

    world.clip()
    world.refresh.refresh(user_id=world.owner)
    assert world.queries.get(world.owner).clip_count == 1


@pytest.mark.unit
def test_an_instance_rule_needs_the_rebuild_and_a_deleted_user_loses_the_profile(world):
    world.clip()
    world.clip(owner=world.other)
    assert world.refresh.rebuild() == 2

    world.hide(INSTANCE)
    assert world.refresh.rebuild() == 0
    world.rules.rules.clear()
    del world.users.users_by_id[world.other]
    assert world.refresh.rebuild() == 1
    assert world.other not in world.profiles.profiles


@pytest.mark.unit
def test_the_listing_orders_by_clips_then_name_and_searches_both_names(world):
    third = uuid4()
    world.users.users_by_id[third] = ("carla", "Zeta", None)
    for owner, clips in ((world.owner, 1), (world.other, 2), (third, 1)):
        for _ in range(clips):
            world.clip(owner=owner)
    world.refresh.rebuild()

    page = world.queries.list(None, 20, 0)
    assert [view.username for view in page.items] == ["bea", "ana", "carla"]
    assert [view.username for view in world.queries.list("zet", 20, 0).items] == ["carla"]
    assert [view.username for view in world.queries.list("  ", 1, 1).items] == ["ana"]  # blank: no search; paged


@pytest.mark.unit
def test_the_star_clip_is_an_own_public_ready_clip(world):
    actor = Actor(id=world.owner, role=Role.USER)
    own, pending, foreign = world.clip(), world.clip(status=VideoProcessingStatus.PENDING), world.clip(owner=world.other)
    hidden = world.clip()
    world.hide(Scope.clip(hidden.id))

    for clip in (pending, foreign, hidden):
        with pytest.raises(StarClipNotAllowedError):
            world.star.choose(actor, clip.id)
    with pytest.raises(StarClipNotFoundError):
        world.star.choose(actor, uuid4())

    world.star.choose(actor, own.id)  # creates the profile, counted
    view = world.queries.get(world.owner)
    assert (view.clip_count, view.star_clip.id, view.star_clip.thumbnail_url) == (1, own.id, f"/videos/{own.id}/thumbnail?v=0")
    world.star.clear(actor)
    assert world.queries.get(world.owner).star_clip is None


@pytest.mark.unit
def test_a_hidden_star_clip_is_not_shown_but_kept_and_a_deleted_one_is_cleared(world):
    actor = Actor(id=world.owner, role=Role.USER)
    star = world.clip()
    world.clip()
    world.star.choose(actor, star.id)

    world.hide(Scope.clip(star.id))
    world.refresh.refresh(user_id=world.owner)
    assert world.queries.get(world.owner).star_clip is None
    assert world.profiles.get(world.owner).star_clip_id == star.id

    world.videos.videos.pop(star.id)
    world.refresh.rebuild()
    assert world.profiles.get(world.owner).star_clip_id is None  # decision 35: not reassigned
    assert world.queries.get(world.owner).clip_count == 1


@pytest.mark.unit
def test_the_avatar_is_served_only_for_a_visible_clipper(world):
    with pytest.raises(ClipperNotFoundError):
        world.queries.avatar(world.owner)
    world.clip()
    world.refresh.refresh(user_id=world.owner)
    assert world.queries.avatar(world.owner) == (b"\x89PNG", "image/png")
    world.clip(owner=world.other)
    world.refresh.refresh(user_id=world.other)
    with pytest.raises(ClipperNotFoundError):
        world.queries.avatar(world.other)  # visible, but without an avatar


@pytest.mark.unit
@pytest.mark.parametrize("survivor_has_star", [False, True])
def test_a_merge_recounts_the_survivor_and_keeps_one_star_clip(world, survivor_has_star):
    # B-082, decision 40: the survivor's star clip or, if it has none, the removed account's.
    from app.modules.clippers.domain.profiles import ClipperProfile

    own, theirs = world.clip(), world.clip(owner=world.other)
    world.profiles.save(ClipperProfile(world.other, "bea", None, clip_count=1, star_clip_id=theirs.id))
    if survivor_has_star:
        world.profiles.save(ClipperProfile(world.owner, "ana", "Ana", clip_count=1, star_clip_id=own.id))
    world.videos.reassign_owner(world.other, world.owner)  # the videos step goes first

    profile = world.refresh.merge(world.owner, world.other)
    world.refresh.merge(world.owner, world.other)  # repeating it changes nothing more

    assert profile.clip_count == 2
    assert world.profiles.get(world.owner).star_clip_id == (own.id if survivor_has_star else theirs.id)
    assert world.other not in world.profiles.profiles
