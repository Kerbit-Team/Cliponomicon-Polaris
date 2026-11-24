from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse

from app.shared.domain.actor import Actor
from app.shared.wiring import (
    get_optional_current_actor,
    get_unit_of_work,
    require_super_admin_actor,
)
from app.modules.media.domain.media import VideoProcessingStatus, VideoVariantType
from app.modules.media.domain.ports import (
    MediaProcessingRepository,
    VideoProcessingQueue,
    VideoStorage,
)
from app.modules.media.wiring import (
    get_media_processing_repository,
    get_video_processing_queue,
    get_video_storage,
)
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.entrypoints.schemas import VideoDetailResponse
from app.modules.videos.wiring import get_get_video
from app.shared.infrastructure.logging import get_logger
from app.shared.domain.unit_of_work import UnitOfWork


router = APIRouter(tags=["videos"])
logger = get_logger(__name__)


def _get_accessible_video(video_id: UUID, current_user: Actor | None, get_video_use_case: GetVideo):
    try:
        return get_video_use_case.execute(video_id, current_user)
    except VideoNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    except VideoPermissionError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not allowed to access that video",
        )


def _ensure_file_exists(path) -> None:
    if path is None or not path.exists() or not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video file not found",
        )


@router.get("/videos/{video_id}/download")
def download_video(
    video_id: UUID,
    current_user: Actor | None = Depends(get_optional_current_actor),
    get_video_use_case: GetVideo = Depends(get_get_video),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    video = _get_accessible_video(video_id, current_user, get_video_use_case)
    original_path = video_storage.get_original_path(video_id)
    _ensure_file_exists(original_path)

    return FileResponse(
        original_path,
        media_type="application/octet-stream",
        filename=video.original_filename,
    )


@router.get("/videos/{video_id}/stream")
def stream_video(
    video_id: UUID,
    variant_type: VideoVariantType = Query(default=VideoVariantType.LOW_H264),
    current_user: Actor | None = Depends(get_optional_current_actor),
    get_video_use_case: GetVideo = Depends(get_get_video),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    video = _get_accessible_video(video_id, current_user, get_video_use_case)
    if variant_type == VideoVariantType.ORIGINAL:
        original_path = video_storage.get_original_path(video_id)
        _ensure_file_exists(original_path)
        media_type = (
            "video/webm"
            if original_path.suffix.lower() == ".webm"
            else "video/mp4"
        )

        return FileResponse(
            original_path,
            media_type=media_type,
            filename=video.original_filename,
            content_disposition_type="inline",
        )

    if video.processing_status != VideoProcessingStatus.READY:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Video is not ready",
        )

    variant_path = video_storage.get_variant_path(video_id, variant_type)
    _ensure_file_exists(variant_path)

    return FileResponse(
        variant_path,
        media_type="video/mp4",
        filename=f"{video_id}-{variant_type.value}.mp4",
        content_disposition_type="inline",
    )


def _clip_video_response(
    video_id: UUID,
    current_user: Actor | None,
    get_video_use_case: GetVideo,
    video_storage: VideoStorage,
    *,
    prefer_original_h264: bool = True,
) -> FileResponse:
    video = _get_accessible_video(video_id, current_user, get_video_use_case)
    if video.processing_status != VideoProcessingStatus.READY:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Video is not ready",
        )

    variant_path = (
        video_storage.get_variant_path(video_id, VideoVariantType.ORIGINAL_H264)
        if prefer_original_h264
        else None
    )
    if variant_path is None:
        variant_path = video_storage.get_variant_path(video_id, VideoVariantType.LOW_H264)
    _ensure_file_exists(variant_path)

    return FileResponse(
        variant_path,
        media_type="video/mp4",
        filename=f"{video_id}.mp4",
        content_disposition_type="inline",
    )


@router.get("/clip/{video_id}")
def clip_video(
    video_id: UUID,
    current_user: Actor | None = Depends(get_optional_current_actor),
    get_video_use_case: GetVideo = Depends(get_get_video),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    return _clip_video_response(video_id, current_user, get_video_use_case, video_storage)


@router.get("/clip/{video_id}/h264")
def clip_video_h264(
    video_id: UUID,
    current_user: Actor | None = Depends(get_optional_current_actor),
    get_video_use_case: GetVideo = Depends(get_get_video),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    return _clip_video_response(
        video_id,
        current_user,
        get_video_use_case,
        video_storage,
        prefer_original_h264=False,
    )


@router.get("/videos/{video_id}/thumbnail")
def get_video_thumbnail(
    video_id: UUID,
    current_user: Actor | None = Depends(get_optional_current_actor),
    get_video_use_case: GetVideo = Depends(get_get_video),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    _get_accessible_video(video_id, current_user, get_video_use_case)
    thumbnail_path = video_storage.get_thumbnail_path(video_id)
    _ensure_file_exists(thumbnail_path)

    return FileResponse(
        thumbnail_path,
        media_type="image/jpeg",
        filename=f"{video_id}-thumbnail.jpg",
        content_disposition_type="inline",
    )


@router.post("/videos/{video_id}/processing/retry", response_model=VideoDetailResponse)
def retry_video_processing(
    video_id: UUID,
    current_user: Actor = Depends(require_super_admin_actor),
    media_repository: MediaProcessingRepository = Depends(get_media_processing_repository),
    video_storage: VideoStorage = Depends(get_video_storage),
    video_processing_queue: VideoProcessingQueue = Depends(get_video_processing_queue),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> VideoDetailResponse:
    video = media_repository.get_by_id(video_id)
    if video is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video not found",
        )
    if video.processing_status == VideoProcessingStatus.READY:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Video processing is already complete",
        )

    try:
        video_storage.delete_processing_outputs(video_id)
        reset_video = media_repository.reset_processing(video_id)
        unit_of_work.commit()
        if reset_video is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Video not found",
            )
        video_processing_queue.enqueue(video_id, force=True)
    except HTTPException:
        raise
    except Exception as error:
        logger.exception(
            "Failed to retry video processing video_id=%s requested_by=%s "
            "queue_backend=%s error_type=%s",
            video_id,
            current_user.id,
            type(video_processing_queue).__name__,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Video processing queue is unavailable",
        )

    logger.info(
        "Video processing retry enqueued video_id=%s requested_by=%s "
        "previous_status=%s new_status=%s queue_backend=%s",
        video_id,
        current_user.id,
        video.processing_status.value,
        reset_video.processing_status.value,
        type(video_processing_queue).__name__,
    )
    return VideoDetailResponse.from_domain(
        reset_video,
        current_user=current_user,
        is_favorite=False,
        reaction_counts={},
    )
