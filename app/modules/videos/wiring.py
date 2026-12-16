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
from app.modules.videos.application.clips import Clips
from app.modules.videos.application.list_favorites import ListFavorites
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.application.storage_use import ReadStorageUse
from app.modules.videos.application.upload_video import UploadVideo
from app.modules.videos.application.update_video import UpdateVideo
from app.modules.videos.application.reassign_clips import ReassignClipsOfUser
from app.modules.videos.domain.jobs import ReassignClips
from app.modules.media.domain.ports import VideoStorage
from app.modules.catalog.domain.ports import VideoCategoryRepository, VideoTagRepository
from app.modules.accounts.public import UserNames
from app.modules.accounts.wiring import get_user_names
from app.modules.catalog.public import ReadCatalog
from app.modules.catalog.wiring import get_read_catalog, get_video_category_repository, get_video_tag_repository
from app.modules.interactions.domain.ports import CommentRepository, InteractionRepository, ViewRepository
from app.modules.interactions.infrastructure.repository import (
    SqlAlchemyCommentRepository,
    SqlAlchemyInteractionRepository,
    SqlAlchemyViewRepository,
)
from app.modules.videos.domain.ports import CatalogReferences, ClipInteractions, InteractionsOfClips, OriginalFiles, VideoRepository
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.media.public import FilesOfClips, RetryVideoProcessing
from app.modules.discovery.public import DailyCarousel
from app.modules.discovery.wiring import build_daily_carousel, get_carousel_store
from app.modules.media.wiring import (
    get_clip_processing,
    get_files_of_clips,
    get_processing_records,
    get_retry_video_processing,  # noqa: F401 (the routes of videos reach it through this wiring)
    get_video_storage,
)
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


def get_clips(video_repository: VideoRepository = Depends(get_video_repository)) -> Clips:
    return Clips(video_repository)


class _InteractionsOfClips(InteractionsOfClips):
    """``InteractionsOfClips`` over the repositories of interactions (wiring may use any module)."""

    def __init__(self, interactions: InteractionRepository, views: ViewRepository, comments: CommentRepository) -> None:
        self.interactions = interactions
        self.views = views
        self.comments = comments

    def read(self, video_ids, viewer_id):
        anonymous = viewer_id is None
        return ClipInteractions(
            favorite_ids=set() if anonymous else self.interactions.favorites_among(viewer_id, video_ids),
            reaction_counts=self.interactions.reaction_counts_by_video(video_ids),
            comment_counts=self.comments.counts(video_ids),
            seen_at=None if anonymous else self.views.seen_at_by_video(viewer_id, video_ids),
        )

    def seen_ids(self, viewer_id):
        return self.views.seen_ids(viewer_id)

    def favorite_ids(self, viewer_id):
        return self.interactions.favorite_ids(viewer_id)


def get_interactions_of_clips(db: Session = Depends(get_db)) -> InteractionsOfClips:
    # Built here and not with the dependencies of interactions.wiring, which imports this module.
    return _InteractionsOfClips(
        SqlAlchemyInteractionRepository(db), SqlAlchemyViewRepository(db), SqlAlchemyCommentRepository(db)
    )


def get_list_videos(
    video_repository: VideoRepository = Depends(get_video_repository),
    check_access: CheckAccess = Depends(get_check_access),
    interactions: InteractionsOfClips = Depends(get_interactions_of_clips),
) -> ListVideos:
    return ListVideos(video_repository, check_access, interactions)


def get_list_favorites(
    video_repository: VideoRepository = Depends(get_video_repository),
    check_access: CheckAccess = Depends(get_check_access),
    interactions: InteractionsOfClips = Depends(get_interactions_of_clips),
) -> ListFavorites:
    return ListFavorites(video_repository, check_access, interactions)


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


class _OriginalFiles(OriginalFiles):
    """``OriginalFiles`` over the storage of media."""

    def __init__(self, storage: VideoStorage) -> None:
        self.storage = storage

    def save_original(self, *, video_id, original_filename, content_type, file):
        self.storage.save_original(
            video_id=video_id, original_filename=original_filename, content_type=content_type, file=file
        )

    def delete_original(self, video_id):
        self.storage.delete_original(video_id)

    def size_of(self, video_id):
        return self.storage.size_of(video_id)

    def free_bytes(self):
        return self.storage.free_bytes()


def get_upload_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    manage_rules: ManageRules = Depends(get_manage_rules),
    catalog: CatalogReferences = Depends(get_catalog_references),
) -> UploadVideo:
    # The same request session for both: the clip and its rules are saved in one commit.
    return UploadVideo(video_repository, _OriginalFiles(video_storage), unit_of_work, manage_rules, catalog)


def get_clip_access_rules(
    video_repository: VideoRepository = Depends(get_video_repository),
    manage_rules: ManageRules = Depends(get_manage_rules),
) -> ClipAccessRules:
    return ClipAccessRules(video_repository, manage_rules)


# The routes of videos reach access's dependencies through this wiring.
get_my_links = get_manage_links
get_link_opener = get_open_links
get_grant_of_link = get_link_grant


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
    files: FilesOfClips
    catalog: ReadCatalog
    users: UserNames
    storage_use: ReadStorageUse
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
            files=get_files_of_clips(session),
            users=get_user_names(session),
            catalog=get_read_catalog(get_video_category_repository(session), get_video_tag_repository(session)),
            rules=build_rules_console(session),
            storage_use=ReadStorageUse(video_repository, _OriginalFiles(video_storage)),
            list_videos=ListVideos(video_repository, check_access),
            get_video=GetVideo(video_repository, check_access),
            delete_video=DeleteVideo(video_repository, unit_of_work, audit_log),
            retry_processing=RetryVideoProcessing(
                get_clip_processing(session),
                get_processing_records(session),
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
