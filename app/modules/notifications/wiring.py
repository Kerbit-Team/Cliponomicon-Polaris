"""Mounts notifications: deliveries, the Discord channel, the shareable clips of videos and media, and its orders."""

from pathlib import Path
from uuid import UUID

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.public import Action, CheckAccess
from app.modules.access.wiring import get_check_access, open_check_access
from app.modules.accounts.public import UserNames
from app.modules.accounts.wiring import get_user_names
from app.modules.media.domain.media import VideoVariantType
from app.modules.videos.public import VideoProcessingStatus
from app.modules.media.domain.ports import VideoStorage
from app.modules.media.wiring import get_video_storage
from app.modules.notifications.application.notices import DiscordConfig, Notices
from app.modules.notifications.domain.jobs import NotifyCarousel, NotifyClipReady
from app.modules.notifications.domain.ports import DiscordChannel, ShareableClips
from app.modules.notifications.domain.share import ShareCard
from app.modules.notifications.infrastructure.discord_webhook import DiscordWebhookChannel
from app.modules.notifications.infrastructure.repository import SqlAlchemyDeliveryRepository
from app.modules.notifications.public import DiscordSettings
from app.modules.settings.public import read_settings
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.public import clip_facts
from app.modules.videos.wiring import get_video_repository
from app.shared.domain.jobs import JobRoute
from app.shared.infrastructure.db.session import SessionLocal
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork


class _VideosShareableClips(ShareableClips):
    """A clip of videos with its files in media, shown outside only when ready and anyone may view and embed it."""

    def __init__(self, videos: VideoRepository, check_access: CheckAccess, storage: VideoStorage, users: UserNames) -> None:
        self.videos = videos
        self.check_access = check_access
        self.storage = storage
        self.users = users

    def _shareable(self, clip_id: UUID):
        video = self.videos.get_by_id(clip_id)
        if video is None or video.processing_status != VideoProcessingStatus.READY:
            return None
        # «Embed» needs «view» first (decide), so one question covers both (decision 43).
        return video if self.check_access.can(None, Action.EMBED, clip_facts(video)) else None

    def card(self, clip_id: UUID) -> ShareCard | None:
        video = self._shareable(clip_id)
        if video is None:
            return None
        name = self.users.read([video.owner_id]).get(video.owner_id)
        owner = (name.display_name or name.username) if name is not None else "usuario"
        return ShareCard(video.id, video.title, owner, video.width, video.height, video.thumbnail_path is not None)

    def video_file(self, clip_id: UUID) -> Path | None:
        if self._shareable(clip_id) is None:
            return None
        return self.storage.get_variant_path(clip_id, VideoVariantType.ORIGINAL_H264) or self.storage.get_variant_path(
            clip_id, VideoVariantType.LOW_H264
        )

    def thumbnail_file(self, clip_id: UUID) -> Path | None:
        return self.storage.get_thumbnail_path(clip_id) if self._shareable(clip_id) is not None else None


def discord_config() -> DiscordConfig:
    settings = read_settings(DiscordSettings)
    return DiscordConfig(
        enabled=settings.enabled,
        clip_webhook_url=settings.webhook_url.get_secret_value() if settings.webhook_url else None,
        carousel_webhook_url=settings.carousel_webhook_url.get_secret_value() if settings.carousel_webhook_url else None,
        public_base_url=settings.public_clip_base_url,
    )


def frontend_clip_template() -> str | None:
    return read_settings(DiscordSettings).frontend_clip_url


def get_discord_channel() -> DiscordChannel:
    return DiscordWebhookChannel()


def get_shareable_clips(
    videos: VideoRepository = Depends(get_video_repository),
    check_access: CheckAccess = Depends(get_check_access),
    storage: VideoStorage = Depends(get_video_storage),
    users: UserNames = Depends(get_user_names),
) -> ShareableClips:
    return _VideosShareableClips(videos, check_access, storage, users)


def build_notices(session: Session, channel: DiscordChannel | None = None) -> Notices:
    """For the worker and the probe command, on a session they already have."""
    return Notices(
        SqlAlchemyDeliveryRepository(session),
        _VideosShareableClips(
            SqlAlchemyVideoRepository(session), open_check_access(session), get_video_storage(), get_user_names(session)
        ),
        channel or get_discord_channel(),
        SqlAlchemyUnitOfWork(session),
        discord_config,
        utc_now,
    )


def _notify_clip_ready(order: NotifyClipReady) -> None:
    with SessionLocal() as session:
        build_notices(session).clip_ready(order.clip_id, order.last_attempt)


def _notify_carousel(order: NotifyCarousel) -> None:
    with SessionLocal() as session:
        build_notices(session).carousel(order.day, order.clip_ids, order.last_attempt)


# The orders notifications runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (JobRoute(NotifyClipReady, _notify_clip_ready), JobRoute(NotifyCarousel, _notify_carousel))
