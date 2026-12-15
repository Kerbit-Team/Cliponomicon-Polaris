"""Mounts discovery: the Redis store, the public clips of videos, the local day and its order."""

from collections.abc import Iterable
from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from app.modules.access.public import Action, CheckAccess
from app.modules.access.wiring import open_check_access
from app.modules.discovery.application.carousel import DailyCarousel
from app.modules.discovery.domain.jobs import SelectDailyCarousel
from app.modules.discovery.domain.ports import CarouselStore, PublicClipIds
from app.modules.discovery.infrastructure.carousel_store import RedisCarouselStore
from app.modules.orchestration.public import OrchestrationSettings
from app.modules.settings.public import read_settings
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.public import clip_facts
from app.shared.domain.jobs import JobRoute
from app.shared.infrastructure.db.session import SessionLocal
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox
from app.shared.infrastructure.redis_client import get_redis


class _VideosPublicClipIds(PublicClipIds):
    def __init__(self, videos: VideoRepository, check_access: CheckAccess) -> None:
        self.videos = videos
        self.check_access = check_access

    def all(self) -> list[UUID]:
        return [clip.id for clip in self.videos.ready_clips(self.check_access.view_filter(None))]

    def still_public(self, clip_ids: Iterable[UUID]) -> set[UUID]:
        from app.modules.videos.public import VideoProcessingStatus

        public = set()
        for clip_id in clip_ids:  # at most 5
            video = self.videos.get_by_id(clip_id)
            if (
                video is not None
                and video.processing_status == VideoProcessingStatus.READY
                and self.check_access.can(None, Action.VIEW, clip_facts(video))
            ):
                public.add(clip_id)
        return public


def local_today() -> date:
    """The day on the instance clock: the zone of the scheduled tasks (Configuración › Orquestación)."""
    return datetime.now(ZoneInfo(read_settings(OrchestrationSettings).timezone)).date()


def get_carousel_store() -> CarouselStore:
    return RedisCarouselStore(get_redis())


def build_daily_carousel(videos: VideoRepository, check_access: CheckAccess, store: CarouselStore) -> DailyCarousel:
    """For ``videos/wiring.py``, which serves ``GET /carousel`` (plan answer) with its own repository."""
    return DailyCarousel(store, _VideosPublicClipIds(videos, check_access), local_today)


def _select_daily_carousel(_order: SelectDailyCarousel) -> None:
    with SessionLocal() as session:
        carousel = DailyCarousel(
            get_carousel_store(),
            _VideosPublicClipIds(SqlAlchemyVideoRepository(session), open_check_access(session)),
            local_today,
        )
        carousel.select(SqlAlchemyOutbox(session), SqlAlchemyUnitOfWork(session))


# The orders discovery runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (JobRoute(SelectDailyCarousel, _select_daily_carousel),)
