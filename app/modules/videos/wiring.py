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
from app.modules.media.wiring import get_video_storage
from app.shared.infrastructure.db.session import get_db
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.wiring import get_unit_of_work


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
) -> DeleteVideo:
    return DeleteVideo(video_repository, video_storage, unit_of_work)


