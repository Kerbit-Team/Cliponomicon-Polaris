"""Joining the interactions of two merged accounts (B-082, decision 40 and the answers of 2026-12-01)."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.interactions.application.merge_user import MergeInteractionsOfUser
from app.modules.interactions.domain.merge import ReactionRow, merge_reactions, merge_views
from app.modules.interactions.domain.views import VideoView, ViewOrigin
from app.modules.videos.public import Clips
from tests.factories import make_video
from tests.fakes import FakeInteractionMergeStore, FakeUnitOfWork, FakeVideoRepository

T0 = datetime(2026, 11, 1, 12, 0, 0)
SURVIVOR, REMOVED, CLIP, OTHER_CLIP = uuid4(), uuid4(), uuid4(), uuid4()


def view(user, **changes) -> VideoView:
    values = dict(
        video_id=CLIP, user_id=user, seen=True, seen_at=T0, first_seen_at=T0, last_seen_at=T0, view_count=1,
        last_origin=ViewOrigin.DIRECT, last_device="desktop",
    )
    return VideoView(**(values | changes))


def reaction(emoji: str, minutes: int, video=CLIP) -> ReactionRow:
    at = T0 + timedelta(minutes=minutes)
    return ReactionRow(video, emoji, at, at)


# --- Views ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_two_views_keep_the_first_and_last_dates_and_add_up_the_plays() -> None:
    mine = view(SURVIVOR, first_seen_at=T0 + timedelta(days=2), last_seen_at=T0 + timedelta(days=3), view_count=2)
    theirs = view(
        REMOVED, seen_at=T0, first_seen_at=T0, last_seen_at=T0 + timedelta(days=5), view_count=3,
        last_origin=ViewOrigin.CAROUSEL, last_device="phone",
    )

    merged = merge_views(mine, theirs)

    assert merged.user_id == SURVIVOR
    assert (merged.first_seen_at, merged.last_seen_at, merged.view_count) == (T0, T0 + timedelta(days=5), 5)
    # The origin and device of the view seen most recently.
    assert (merged.last_origin, merged.last_device) == (ViewOrigin.CAROUSEL, "phone")


@pytest.mark.unit
def test_a_clip_stays_seen_if_either_account_saw_it_with_the_earliest_seen_date() -> None:
    unmarked = view(SURVIVOR, seen=False, seen_at=T0 - timedelta(days=9))
    seen = view(REMOVED, seen_at=T0 + timedelta(days=1))
    both = merge_views(view(SURVIVOR, seen_at=T0 + timedelta(days=4)), view(REMOVED, seen_at=T0 + timedelta(days=1)))

    assert (merge_views(unmarked, seen).seen, merge_views(unmarked, seen).seen_at) == (True, T0 + timedelta(days=1))
    assert both.seen_at == T0 + timedelta(days=1)
    assert merge_views(view(SURVIVOR, seen=False), view(REMOVED, seen=False)).seen is False


@pytest.mark.unit
def test_views_only_marked_by_hand_have_no_play_dates() -> None:
    by_hand = view(SURVIVOR, first_seen_at=None, last_seen_at=None, view_count=0, last_origin=None, last_device=None)

    merged = merge_views(by_hand, view(REMOVED, first_seen_at=None, last_seen_at=None, view_count=0, last_origin=None))

    assert (merged.first_seen_at, merged.last_seen_at, merged.view_count, merged.last_origin) == (None, None, 0, None)


# --- Reactions ------------------------------------------------------------------------------------


@pytest.mark.unit
def test_reactions_join_without_repeating_an_emoji_and_keep_the_most_recent_over_the_maximum() -> None:
    mine = [reaction("👍", 1), reaction("😂", 5)]
    theirs = [reaction("👍", 9), reaction("🔥", 3)]

    assert [r.reaction_type for r in merge_reactions(mine, theirs, 5)] == ["👍", "😂", "🔥"]
    assert merge_reactions(mine, theirs, 5)[0].updated_at == T0 + timedelta(minutes=9)  # the newer 👍
    assert [r.reaction_type for r in merge_reactions(mine, theirs, 2)] == ["👍", "😂"]


# --- The use case ---------------------------------------------------------------------------------


@pytest.fixture
def store():
    store = FakeInteractionMergeStore()
    # Both marked CLIP as favourite; only the removed one OTHER_CLIP.
    store.favorite_rows = {(SURVIVOR, CLIP): T0 + timedelta(days=3), (REMOVED, CLIP): T0, (REMOVED, OTHER_CLIP): T0}
    store.view_rows = {
        (SURVIVOR, CLIP): view(SURVIVOR, view_count=2),
        (REMOVED, CLIP): view(REMOVED, view_count=1),
        (REMOVED, OTHER_CLIP): view(REMOVED, video_id=OTHER_CLIP),
    }
    store.reaction_rows = {(SURVIVOR, CLIP): [reaction("👍", 1)], (REMOVED, CLIP): [reaction("😂", 2), reaction("🔥", 3)]}
    store.comment_authors = {uuid4(): [REMOVED, None], uuid4(): [SURVIVOR, REMOVED]}
    return store


@pytest.fixture
def videos():
    return FakeVideoRepository([make_video(id=CLIP, favorite_count=2), make_video(id=OTHER_CLIP, favorite_count=1)])


def counts(videos) -> dict:
    return {video.id: video.favorite_count for video in videos.videos.values()}


@pytest.mark.unit
def test_everything_of_the_removed_account_passes_to_the_survivor_without_repeats(store, videos) -> None:
    uow = FakeUnitOfWork()

    MergeInteractionsOfUser(store, Clips(videos), uow).execute(SURVIVOR, REMOVED, max_reactions=2)

    assert {key[0] for key in [*store.favorite_rows, *store.view_rows, *store.reaction_rows]} == {SURVIVOR}
    # One favourite per clip, with the earliest date, and the counts follow.
    assert store.favorite_rows == {(SURVIVOR, CLIP): T0, (SURVIVOR, OTHER_CLIP): T0}
    assert counts(videos) == {CLIP: 1, OTHER_CLIP: 1} and videos.locked == [{CLIP, OTHER_CLIP}]
    assert store.view_rows[(SURVIVOR, CLIP)].view_count == 3
    assert store.view_rows[(SURVIVOR, OTHER_CLIP)].user_id == SURVIVOR
    assert [r.reaction_type for r in store.reaction_rows[(SURVIVOR, CLIP)]] == ["🔥", "😂"]
    assert sorted(map(str, sum(store.comment_authors.values(), []))) == sorted(map(str, [SURVIVOR, None, SURVIVOR, SURVIVOR]))
    assert uow.commits == 1


@pytest.mark.unit
def test_repeating_the_order_changes_nothing_more(store, videos) -> None:
    merge = MergeInteractionsOfUser(store, Clips(videos), FakeUnitOfWork())
    merge.execute(SURVIVOR, REMOVED, max_reactions=2)
    after = (dict(store.favorite_rows), counts(videos), dict(store.view_rows), dict(store.reaction_rows))

    merge.execute(SURVIVOR, REMOVED, max_reactions=2)

    assert (store.favorite_rows, counts(videos), store.view_rows, store.reaction_rows) == after
