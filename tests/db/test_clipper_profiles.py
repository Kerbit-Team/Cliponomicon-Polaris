"""Clipper profiles in SQL (B-073): videos' count of ready public clips, the stored profile, its order and search."""

from io import BytesIO
from uuid import UUID

import pytest
from sqlalchemy import update

from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
from app.modules.access.public import ANONYMOUS, AccessRule, Action, Effect, Scope
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.catalog.domain.catalog import VideoCategoryCreate
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoCategoryRepository, SqlAlchemyVideoTagRepository
from app.modules.catalog.wiring import get_read_catalog
from app.modules.accounts.wiring import get_user_names
from app.modules.clippers.application.profiles import ClipperQueries, RefreshClippers
from app.modules.clippers.infrastructure.repository import SqlAlchemyClipperProfileRepository
from app.modules.clippers.wiring import _AccountsClipperUsers, _CatalogCategoryNames, _VideosClipCards, _VideosPublicClips
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.models import VideoModel
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_check_access, sql_upload_video


def _user(session, username, display_name=None, avatar=None) -> UUID:
    user = UserModel(
        username=username, display_name=display_name, password_hash="x", ldap=False, role="user", is_active=True,
        avatar_image=avatar,
    )
    session.add(user)
    session.commit()
    return UUID(user.id)


def _clip(session, owner_id, *, ready=True, category_ids=()):
    clip = sql_upload_video(session).execute(
        UploadVideoCommand(
            owner_id=owner_id, title="clip", description="", original_filename="clip.mp4", content_type="video/mp4",
            file=BytesIO(b"video"), category_ids=list(category_ids),
        ),
        Actor(id=owner_id, role=Role.USER),
    )
    if ready:
        session.execute(update(VideoModel).where(VideoModel.id == str(clip.id)).values(processing_status="ready"))
        session.commit()
    return clip


def _services(session):
    check = sql_check_access(session)
    videos = SqlAlchemyVideoRepository(session)
    profiles = SqlAlchemyClipperProfileRepository(session)
    users = _AccountsClipperUsers(get_user_names(session))
    refresh = RefreshClippers(profiles, _VideosPublicClips(videos, check), users, SqlAlchemyUnitOfWork(session))
    catalog = get_read_catalog(SqlAlchemyVideoCategoryRepository(session), SqlAlchemyVideoTagRepository(session))
    queries = ClipperQueries(profiles, users, _CatalogCategoryNames(catalog), _VideosClipCards(videos, check))
    return refresh, queries


@pytest.mark.db
def test_the_count_follows_ready_public_clips_and_their_categories(session) -> None:
    ana = _user(session, "ana", "Ana", avatar=b"\x89PNG\r\n\x1a\nimage")
    games = SqlAlchemyVideoCategoryRepository(session).create(VideoCategoryCreate(name="Juegos"))
    session.commit()
    _clip(session, ana, category_ids=[games.id])
    _clip(session, ana, ready=False, category_ids=[games.id])
    hidden = _clip(session, ana)
    SqlAlchemyAccessRuleRepository(session).add(
        AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(hidden.id), created_at=utc_now())
    )
    session.commit()
    refresh, queries = _services(session)

    refresh.refresh(user_id=ana)

    view = queries.get(ana)
    assert (view.username, view.display_name, view.has_avatar, view.clip_count) == ("ana", "Ana", True, 1)
    assert (view.star_category.id, view.star_category.name) == (games.id, "Juegos")
    assert queries.avatar(ana) == (b"\x89PNG\r\n\x1a\nimage", "image/png")


@pytest.mark.db
def test_the_listing_orders_by_clips_then_name_and_searches_names_literally(session) -> None:
    ana, bea, carla = _user(session, "ana"), _user(session, "bea"), _user(session, "carla_100%", "Zeta")
    for owner, clips in ((ana, 1), (bea, 2), (carla, 1)):
        for _ in range(clips):
            _clip(session, owner)
    nobody = _user(session, "nobody")
    _clip(session, nobody, ready=False)
    refresh, queries = _services(session)

    assert refresh.rebuild() == 3
    assert [view.username for view in queries.list(None, 20, 0).items] == ["bea", "ana", "carla_100%"]
    assert [view.username for view in queries.list("zet", 20, 0).items] == ["carla_100%"]
    assert [view.username for view in queries.list("0%", 20, 0).items] == ["carla_100%"]  # % is not a wildcard
    assert queries.list("_", 20, 0).total == 1
    page = queries.list(None, 1, 1)
    assert ([view.username for view in page.items], page.total) == (["ana"], 3)


@pytest.mark.db
def test_a_star_clip_of_a_deleted_clip_is_cleared_and_a_deleted_user_loses_the_profile(session) -> None:
    ana, bea = _user(session, "ana"), _user(session, "bea")
    star, _ = _clip(session, ana), _clip(session, ana)
    _clip(session, bea)
    refresh, queries = _services(session)
    refresh.rebuild()
    profiles = SqlAlchemyClipperProfileRepository(session)
    profile = profiles.get(ana)
    profile.star_clip_id = star.id
    profiles.save(profile)
    session.commit()
    assert queries.get(ana).star_clip.id == star.id

    SqlAlchemyVideoRepository(session).delete(star.id)
    session.delete(session.get(UserModel, str(bea)))
    session.commit()
    refresh.rebuild()

    assert (profiles.get(ana).star_clip_id, profiles.get(ana).clip_count) == (None, 1)
    assert profiles.get(bea) is None
