"""Seen and not seen in SQL (B-070): the upsert, marking by hand and the ``?seen=`` filter."""

from datetime import datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.modules.access.domain.rules import view_filter
from app.modules.access.public import ANONYMOUS, REGISTERED, AccessRule, Action, Effect, Scope
from app.modules.interactions.domain.views import ViewOrigin
from app.modules.interactions.infrastructure.models import VideoViewModel
from app.modules.interactions.infrastructure.repository import SqlAlchemyViewRepository
from app.modules.videos.application.list_videos import ListVideos, ListVideosQuery
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.wiring import get_interactions_of_clips
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_check_access, sql_upload_video

T0 = datetime(2026, 11, 29, 12, 0, 0, 123456)


def _clips(session, owner, count):
    owner_id = UUID(owner.id)
    return [
        sql_upload_video(session).execute(
            UploadVideoCommand(
                owner_id=owner_id, title=f"clip {index}", description="", original_filename="clip.mp4",
                content_type="video/mp4", file=BytesIO(b"video"),
            ),
            Actor(id=owner_id, role=Role.USER),
        )
        for index in range(count)
    ]


@pytest.mark.db
def test_views_add_up_on_one_row_and_unmarking_keeps_it(session, owner) -> None:
    (clip,) = _clips(session, owner, 1)
    views, user = SqlAlchemyViewRepository(session), UUID(owner.id)

    views.record_view(clip.id, user, T0, ViewOrigin.DIRECT, "android")
    views.record_view(clip.id, user, T0 + timedelta(hours=1), ViewOrigin.SEARCH, None)
    SqlAlchemyUnitOfWork(session).commit()

    view = views.get(clip.id, user)
    assert (view.view_count, view.seen, view.seen_at, view.first_seen_at) == (2, True, T0, T0)
    assert (view.last_seen_at, view.last_origin, view.last_device) == (T0 + timedelta(hours=1), ViewOrigin.SEARCH, None)

    views.unmark(clip.id, user)
    views.record_view(clip.id, user, T0 + timedelta(hours=2), ViewOrigin.LINK, None)
    view = views.get(clip.id, user)
    # Seen again: «seen_at» moves to the new view; the first view and the count stay.
    assert (view.seen, view.seen_at, view.first_seen_at, view.view_count) == (True, T0 + timedelta(hours=2), T0, 3)
    assert len(session.scalars(select(VideoViewModel)).all()) == 1


@pytest.mark.db
def test_marking_by_hand_counts_no_view_and_keeps_the_first_date(session, owner) -> None:
    first, second = _clips(session, owner, 2)
    views, user = SqlAlchemyViewRepository(session), UUID(owner.id)
    views.record_view(first.id, user, T0, ViewOrigin.DIRECT, None)

    views.mark_seen([first.id, second.id], user, T0 + timedelta(days=1))

    assert views.get(first.id, user).seen_at == T0 and views.get(first.id, user).view_count == 1
    marked = views.get(second.id, user)
    assert (marked.seen, marked.seen_at, marked.view_count, marked.first_seen_at) == (True, T0 + timedelta(days=1), 0, None)
    assert views.seen_at_by_video(user, [first.id, second.id, uuid4()]) == {first.id: T0, second.id: T0 + timedelta(days=1)}


@pytest.mark.db
def test_the_seen_filter_is_per_user_and_visible_ids_follow_the_acl(session, owner) -> None:
    seen, unseen, hidden = _clips(session, owner, 3)
    views, me, other = SqlAlchemyViewRepository(session), UUID(owner.id), uuid4()
    views.record_view(seen.id, me, T0, ViewOrigin.DIRECT, None)
    views.mark_seen([unseen.id], me, T0)
    views.unmark(unseen.id, me)  # a row that says not seen
    SqlAlchemyUnitOfWork(session).commit()
    repository = SqlAlchemyVideoRepository(session)

    list_videos = ListVideos(repository, sql_check_access(session), get_interactions_of_clips(session))

    def listed(seen_flag, user):
        page = list_videos.execute(ListVideosQuery(seen=seen_flag, limit=10), Actor(id=user, role=Role.USER))
        assert page.total == len(page.items)
        return sorted(video.id for video in page.items)

    assert listed(True, me) == [seen.id]
    assert listed(False, me) == sorted([unseen.id, hidden.id])
    assert listed(True, other) == []  # nothing seen is an empty list, not every clip
    assert listed(False, other) == sorted([seen.id, unseen.id, hidden.id])

    access = view_filter(
        [AccessRule(subject, Effect.BLOCK, Action.VIEW, Scope.clip(hidden.id)) for subject in (ANONYMOUS, REGISTERED)],
        Actor(id=other, role=Role.USER),
    )
    assert sorted(repository.visible_ids(access)) == sorted([seen.id, unseen.id])
    assert repository.visible_ids(access, [hidden.id, seen.id]) == [seen.id]
