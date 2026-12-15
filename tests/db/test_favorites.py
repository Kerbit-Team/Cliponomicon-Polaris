"""Favorites and reactions in SQL (B-098, B-099, B-105): the clip's count, repeated rows and «Mis favoritos»."""

from datetime import datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
from app.modules.access.public import AccessRule, Action, Effect, Scope, Subject
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.catalog.domain.catalog import VideoTagCreate
from app.modules.catalog.infrastructure.models import VideoTagModel
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoTagRepository
from app.modules.interactions.infrastructure.models import VideoFavoriteModel, VideoReactionModel
from app.modules.interactions.infrastructure.repository import SqlAlchemyInteractionRepository
from app.modules.videos.application.list_favorites import ListFavorites
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.models import VideoModel
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.wiring import get_interactions_of_clips
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_check_access, sql_upload_video


@pytest.fixture
def viewer(session_factory) -> Actor:
    with session_factory() as db:
        user = UserModel(username="viewer", display_name="V", password_hash="x", ldap=False, role="user", is_active=True)
        db.add(user)
        db.commit()
        return Actor(id=UUID(user.id), role=Role.USER)


def _clip(session, owner, title="clip") -> UUID:
    owner_id = UUID(owner.id)
    command = UploadVideoCommand(
        owner_id=owner_id, title=title, description="", original_filename="clip.mp4", content_type="video/mp4",
        file=BytesIO(b"video"),
    )
    return sql_upload_video(session).execute(command, Actor(id=owner_id, role=Role.USER)).id


@pytest.mark.db
def test_a_repeated_favorite_or_reaction_undoes_only_itself(session, session_factory, read, owner, viewer, monkeypatch) -> None:
    clip, interactions = _clip(session, owner), SqlAlchemyInteractionRepository(session)
    assert interactions.add_favorite(clip, viewer.id)
    interactions.set_reaction(clip, viewer.id, "like")
    SqlAlchemyUnitOfWork(session).commit()

    SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="pending"))  # something else in the transaction
    assert interactions.add_favorite(clip, viewer.id) is False
    # The same reaction saved by another request between the read and the write: the first read misses it.
    real_scalar, missed = session.scalar, []

    def scalar(statement, *args, **kwargs):
        if not missed:
            missed.append(statement)
            return None
        return real_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(session, "scalar", scalar)
    assert interactions.set_reaction(clip, viewer.id, "like").reaction_type == "like"
    SqlAlchemyUnitOfWork(session).commit()

    assert [tag.name for tag in read(select(VideoTagModel))] == ["pending"]
    assert len(read(select(VideoFavoriteModel))) == len(read(select(VideoReactionModel))) == 1
    assert interactions.add_favorite(uuid4(), viewer.id) is False  # no such clip


@pytest.mark.db
def test_the_count_adds_up_in_the_database_and_never_goes_below_zero(session, session_factory, read, owner) -> None:
    first, second = _clip(session, owner), _clip(session, owner)
    videos = SqlAlchemyVideoRepository(session)
    assert videos.get_by_id(first).favorite_count == 0  # loaded before someone else changes it
    with session_factory() as other:
        other.execute(update(VideoModel).where(VideoModel.id == str(first)).values(favorite_count=5))
        other.commit()

    videos.lock([first, second])
    videos.change_favorite_counts([first], 1)
    videos.change_favorite_counts([second], -1)
    SqlAlchemyUnitOfWork(session).commit()

    assert {clip.id: clip.favorite_count for clip in read(select(VideoModel))} == {str(first): 6, str(second): 0}
    assert videos.titles([first, uuid4()]) == {first: "clip"}


@pytest.mark.db
def test_my_favorites_come_last_marked_first_without_the_clips_hidden_by_the_acl(session, owner, viewer) -> None:
    clips = [_clip(session, owner, f"clip {index}") for index in range(4)]
    marked_at = datetime(2026, 12, 15, 12, 0)
    for minutes, clip in enumerate([clips[2], clips[0], clips[3], clips[1]]):
        session.add(
            VideoFavoriteModel(
                video_id=str(clip), user_id=str(viewer.id), created_at=marked_at + timedelta(minutes=minutes)
            )
        )
    session.add(VideoFavoriteModel(video_id=str(clips[0]), user_id=owner.id))  # someone else's
    SqlAlchemyAccessRuleRepository(session).add(
        AccessRule(Subject.user(viewer.id), Effect.BLOCK, Action.VIEW, Scope.clip(clips[3]), created_at=utc_now())
    )
    SqlAlchemyUnitOfWork(session).commit()
    favorites = ListFavorites(
        SqlAlchemyVideoRepository(session), sql_check_access(session), get_interactions_of_clips(session)
    )

    def page(limit, offset):
        result = favorites.execute(viewer, limit=limit, offset=offset)
        return result.total, [video.id for video in result.items]

    assert page(10, 0) == (3, [clips[1], clips[0], clips[2]])
    assert page(2, 0) == (3, [clips[1], clips[0]])
    assert page(2, 2) == (3, [clips[2]])
    assert page(2, 9) == (3, [])
