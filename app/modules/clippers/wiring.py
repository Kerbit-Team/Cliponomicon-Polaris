"""Mounts clippers: its repository, the ports to videos, access, accounts and catalog, and its orders."""

from collections.abc import Iterable
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.access.public import Action, CheckAccess
from app.modules.access.wiring import get_check_access, open_check_access
from app.modules.clippers.application.profiles import ClipperQueries, RefreshClippers, StarClip
from app.modules.clippers.domain.jobs import MergeClipperProfiles, RebuildClipperProfiles, RefreshClipperProfile
from app.modules.clippers.domain.ports import (
    CategoryNames,
    ClipCards,
    ClipperProfileRepository,
    ClipperUsers,
    PublicClips,
    StarClipView,
)
from app.modules.clippers.domain.profiles import ClipperUser, PublicClip
from app.modules.clippers.infrastructure.repository import SqlAlchemyClipperProfileRepository
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.public import clip_facts
from app.modules.videos.wiring import get_video_repository
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.jobs import JobRoute
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.wiring import get_unit_of_work


class _VideosPublicClips(PublicClips):
    """Ready clips of videos that an anonymous visitor may see, filtered by the ACL in the query."""

    def __init__(self, videos: VideoRepository, check_access: CheckAccess) -> None:
        self.videos = videos
        self.check_access = check_access

    def _clips(self, owner_id: UUID | None) -> list[PublicClip]:
        access = self.check_access.view_filter(None)
        return [
            PublicClip(clip.id, clip.owner_id, clip.created_at, clip.category_ids)
            for clip in self.videos.ready_clips(access, owner_id)
        ]

    def of_owner(self, owner_id: UUID) -> list[PublicClip]:
        return self._clips(owner_id)

    def all(self) -> list[PublicClip]:
        return self._clips(None)

    def owner_of(self, clip_id: UUID) -> UUID | None:
        video = self.videos.get_by_id(clip_id)
        return video.owner_id if video is not None else None

    def existing(self, clip_ids: Iterable[UUID]) -> set[UUID]:
        return self.videos.existing_ids(set(clip_ids))


class _VideosClipCards(ClipCards):
    def __init__(self, videos: VideoRepository, check_access: CheckAccess) -> None:
        self.videos = videos
        self.check_access = check_access

    def public_cards(self, clip_ids: Iterable[UUID]) -> dict[UUID, StarClipView]:
        from app.modules.videos.public import VideoProcessingStatus

        cards = {}
        for clip_id in clip_ids:
            video = self.videos.get_by_id(clip_id)
            if video is None or video.processing_status != VideoProcessingStatus.READY:
                continue
            if not self.check_access.can(None, Action.VIEW, clip_facts(video)):
                continue
            thumbnail = f"/videos/{video.id}/thumbnail?v={video.thumbnail_version}" if video.thumbnail_path else None
            cards[clip_id] = StarClipView(video.id, video.title, thumbnail)
        return cards


def _image_type(image: bytes) -> str:
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if image.startswith(b"RIFF") and image[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


class _AccountsClipperUsers(ClipperUsers):
    """Names and avatars straight from the users table, in one query per page."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def users(self, user_ids: Iterable[UUID]) -> dict[UUID, ClipperUser]:
        from app.modules.accounts.infrastructure.models import UserModel

        ids = [str(user_id) for user_id in user_ids]
        if not ids:
            return {}
        rows = self.session.execute(
            select(UserModel.id, UserModel.username, UserModel.display_name, UserModel.avatar_image.is_not(None)).where(
                UserModel.id.in_(ids)
            )
        )
        return {
            UUID(user_id): ClipperUser(UUID(user_id), username, display_name, bool(has_avatar))
            for user_id, username, display_name, has_avatar in rows
        }

    def avatar(self, user_id: UUID) -> tuple[bytes, str] | None:
        from app.modules.accounts.infrastructure.models import UserModel

        image = self.session.scalar(select(UserModel.avatar_image).where(UserModel.id == str(user_id)))
        return (image, _image_type(image)) if image else None


class _CatalogCategoryNames(CategoryNames):
    def __init__(self, session: Session) -> None:
        self.session = session

    def names(self, category_ids: Iterable[UUID]) -> dict[UUID, str]:
        from app.modules.catalog.infrastructure.models import VideoCategoryModel

        ids = [str(category_id) for category_id in category_ids]
        if not ids:
            return {}
        rows = self.session.execute(select(VideoCategoryModel.id, VideoCategoryModel.name).where(VideoCategoryModel.id.in_(ids)))
        return {UUID(category_id): name for category_id, name in rows}


def get_clipper_profile_repository(db: Session = Depends(get_db)) -> ClipperProfileRepository:
    return SqlAlchemyClipperProfileRepository(db)


def get_public_clips(
    videos: VideoRepository = Depends(get_video_repository), check_access: CheckAccess = Depends(get_check_access)
) -> PublicClips:
    return _VideosPublicClips(videos, check_access)


def get_clip_cards(
    videos: VideoRepository = Depends(get_video_repository), check_access: CheckAccess = Depends(get_check_access)
) -> ClipCards:
    return _VideosClipCards(videos, check_access)


def get_clipper_users(db: Session = Depends(get_db)) -> ClipperUsers:
    return _AccountsClipperUsers(db)


def get_category_names(db: Session = Depends(get_db)) -> CategoryNames:
    return _CatalogCategoryNames(db)


def get_clipper_queries(
    profiles: ClipperProfileRepository = Depends(get_clipper_profile_repository),
    users: ClipperUsers = Depends(get_clipper_users),
    categories: CategoryNames = Depends(get_category_names),
    cards: ClipCards = Depends(get_clip_cards),
) -> ClipperQueries:
    return ClipperQueries(profiles, users, categories, cards)


def get_star_clip(
    profiles: ClipperProfileRepository = Depends(get_clipper_profile_repository),
    clips: PublicClips = Depends(get_public_clips),
    users: ClipperUsers = Depends(get_clipper_users),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> StarClip:
    return StarClip(RefreshClippers(profiles, clips, users, unit_of_work), profiles, clips, unit_of_work)


def _refresh_clippers(session: Session) -> RefreshClippers:
    return RefreshClippers(
        SqlAlchemyClipperProfileRepository(session),
        _VideosPublicClips(SqlAlchemyVideoRepository(session), open_check_access(session)),
        _AccountsClipperUsers(session),
        SqlAlchemyUnitOfWork(session),
    )


def _refresh_profile(order: RefreshClipperProfile) -> None:
    with SessionLocal() as session:
        _refresh_clippers(session).refresh(user_id=order.user_id, clip_id=order.clip_id)


def _rebuild_profiles(_order: RebuildClipperProfiles) -> None:
    with SessionLocal() as session:
        _refresh_clippers(session).rebuild()


def _merge_profiles(order: MergeClipperProfiles) -> None:
    with SessionLocal() as session:
        _refresh_clippers(session).merge(order.survivor_id, order.removed_id)


# The orders clippers runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(RefreshClipperProfile, _refresh_profile),
    JobRoute(RebuildClipperProfiles, _rebuild_profiles),
    JobRoute(MergeClipperProfiles, _merge_profiles),
)
