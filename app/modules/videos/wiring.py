from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.videos.application.delete_video import DeleteVideo
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.application.upload_video import UploadVideo
from app.modules.videos.application.update_video import UpdateVideo
from app.modules.media.domain.ports import VideoStorage
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.media.public import RetryVideoProcessing
from app.modules.media.wiring import get_media_processing_repository, get_video_processing_queue, get_video_storage
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.wiring import get_audit_log, get_unit_of_work


def get_video_repository(db: Session = Depends(get_db)) -> VideoRepository:
    return SqlAlchemyVideoRepository(db)


def get_list_videos(
    video_repository: VideoRepository = Depends(get_video_repository),
) -> ListVideos:
    return ListVideos(video_repository)


def get_get_video(
    video_repository: VideoRepository = Depends(get_video_repository),
) -> GetVideo:
    return GetVideo(video_repository)


def get_update_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> UpdateVideo:
    return UpdateVideo(video_repository, unit_of_work)


def get_upload_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> UploadVideo:
    return UploadVideo(video_repository, video_storage, unit_of_work)


def get_delete_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit_log: AuditLog = Depends(get_audit_log),
) -> DeleteVideo:
    return DeleteVideo(video_repository, video_storage, unit_of_work, audit_log)




@dataclass(frozen=True)
class VideosServices:
    list_videos: ListVideos
    get_video: GetVideo
    delete_video: DeleteVideo
    retry_processing: RetryVideoProcessing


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
        yield VideosServices(
            list_videos=ListVideos(video_repository),
            get_video=GetVideo(video_repository),
            delete_video=DeleteVideo(video_repository, video_storage, unit_of_work, audit_log),
            retry_processing=RetryVideoProcessing(
                get_media_processing_repository(session),
                video_storage,
                get_video_processing_queue(),
                unit_of_work,
                audit_log,
            ),
        )
