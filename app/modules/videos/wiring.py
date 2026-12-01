from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.public import CheckAccess, LinkGrant, ManageLinks, ManageRules, RulesConsole
from app.modules.access.wiring import (
    build_rules_console,
    get_check_access,
    get_link_grant,
    get_manage_links,
    get_open_links,
    get_manage_rules,
    open_check_access,
)
from app.modules.videos.application.clip_links import ClipLinks
from app.modules.videos.application.linked_video import GetLinkedVideo
from app.modules.videos.application.clip_access_rules import ClipAccessRules
from app.modules.videos.application.delete_video import DeleteVideo
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.application.upload_video import UploadVideo
from app.modules.videos.application.update_video import UpdateVideo
from app.modules.videos.application.reassign_clips import ReassignClipsOfUser
from app.modules.videos.domain.jobs import ReassignClips
from app.modules.media.domain.ports import VideoStorage
from app.modules.catalog.domain.ports import VideoCategoryRepository, VideoTagRepository
from app.modules.catalog.wiring import get_video_category_repository, get_video_tag_repository
from app.modules.videos.domain.ports import CatalogReferences, VideoRepository
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.media.public import RetryVideoProcessing
from app.modules.discovery.public import DailyCarousel
from app.modules.discovery.wiring import build_daily_carousel, get_carousel_store
from app.modules.media.wiring import get_media_processing_repository, get_video_storage
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.domain.jobs import JobRoute
from app.shared.wiring import get_audit_log, get_unit_of_work


def get_video_repository(db: Session = Depends(get_db)) -> VideoRepository:
    return SqlAlchemyVideoRepository(db)


def get_list_videos(
    video_repository: VideoRepository = Depends(get_video_repository),
    check_access: CheckAccess = Depends(get_check_access),
) -> ListVideos:
    return ListVideos(video_repository, check_access)


def get_get_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    check_access: CheckAccess = Depends(get_check_access),
) -> GetVideo:
    return GetVideo(video_repository, check_access)


class _CatalogReferences(CatalogReferences):
    """Looks each id up in catalog; a clip names a handful, so one lookup per id is enough."""

    def __init__(self, categories: VideoCategoryRepository, tags: VideoTagRepository) -> None:
        self.categories = categories
        self.tags = tags

    def unknown(self, category_ids, tag_ids):
        categories = [i for i in dict.fromkeys(category_ids) if self.categories.get_by_id(i) is None]
        tags = [i for i in dict.fromkeys(tag_ids) if self.tags.get_by_id(i) is None]
        return categories, tags


def get_catalog_references(
    categories: VideoCategoryRepository = Depends(get_video_category_repository),
    tags: VideoTagRepository = Depends(get_video_tag_repository),
) -> CatalogReferences:
    return _CatalogReferences(categories, tags)


def get_update_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    catalog: CatalogReferences = Depends(get_catalog_references),
) -> UpdateVideo:
    return UpdateVideo(video_repository, unit_of_work, catalog)


def get_upload_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    manage_rules: ManageRules = Depends(get_manage_rules),
    catalog: CatalogReferences = Depends(get_catalog_references),
) -> UploadVideo:
    # The same request session for both: the clip and its rules are saved in one commit.
    return UploadVideo(video_repository, video_storage, unit_of_work, manage_rules, catalog)


def get_clip_access_rules(
    video_repository: VideoRepository = Depends(get_video_repository),
    manage_rules: ManageRules = Depends(get_manage_rules),
) -> ClipAccessRules:
    return ClipAccessRules(video_repository, manage_rules)


# The routes of videos reach access's dependencies through this wiring.
get_my_links = get_manage_links
get_link_opener = get_open_links
get_grant_of_link = get_link_grant


def get_get_video_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    grant: LinkGrant = Depends(get_link_grant),
) -> GetVideo:
    """``GetVideo`` that asks a temporary link instead of the ACL (B-069); for the file routes of ``media``."""
    return GetVideo(video_repository, grant)


def get_linked_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    grant: LinkGrant = Depends(get_link_grant),
) -> GetLinkedVideo:
    return GetLinkedVideo(video_repository, grant)


def get_clip_links(
    video_repository: VideoRepository = Depends(get_video_repository),
    manage_links: ManageLinks = Depends(get_manage_links),
) -> ClipLinks:
    return ClipLinks(video_repository, manage_links)


def get_delete_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> DeleteVideo:
    return DeleteVideo(video_repository, unit_of_work, audit_log)




@dataclass(frozen=True)
class VideosServices:
    list_videos: ListVideos
    get_video: GetVideo
    delete_video: DeleteVideo
    retry_processing: RetryVideoProcessing
    rules: RulesConsole  # the clip's access rules in the detail (B-068)


@contextmanager
def open_videos_services(session_factory: Callable[[], Session] | None = None) -> Iterator[VideosServices]:
    """Build the clip use cases on a session of their own, for the backoffice.

    Why it exists:
        Backoffice screens run outside ``Depends``. One session serves the
        whole action and is closed at the end; tests replace the whole helper.
    """
    with (session_factory or SessionLocal)() as session:
        video_repository = SqlAlchemyVideoRepository(session)
        unit_of_work = SqlAlchemyUnitOfWork(session)
        audit_log = SqlAlchemyAuditLog(session)
        video_storage = get_video_storage()
        check_access = open_check_access(session)
        yield VideosServices(
            rules=build_rules_console(session),
            list_videos=ListVideos(video_repository, check_access),
            get_video=GetVideo(video_repository, check_access),
            delete_video=DeleteVideo(video_repository, unit_of_work, audit_log),
            retry_processing=RetryVideoProcessing(
                get_media_processing_repository(session),
                video_storage,
                SqlAlchemyOutbox(session),
                unit_of_work,
                audit_log,
            ),
        )


def get_daily_carousel(
    videos: VideoRepository = Depends(get_video_repository),
    check_access: CheckAccess = Depends(get_check_access),
    store=Depends(get_carousel_store),
) -> DailyCarousel:
    """``GET /carousel`` lives in videos, which renders the clips; discovery chooses them (B-078, plan answer)."""
    return build_daily_carousel(videos, check_access, store)


def _reassign_clips(order: ReassignClips) -> None:
    with SessionLocal() as session:
        ReassignClipsOfUser(SqlAlchemyVideoRepository(session), SqlAlchemyUnitOfWork(session)).execute(
            order.survivor_id, order.removed_id
        )


# The orders videos runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (JobRoute(ReassignClips, _reassign_clips),)
