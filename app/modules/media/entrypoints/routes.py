from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError
from fastapi.responses import FileResponse

from app.shared.domain.actor import Actor
from app.shared.wiring import (
    get_current_actor,
    get_optional_current_actor,
    require_super_admin_actor,
)
from app.modules.access.public import Action, LinkGrant
from app.modules.media.domain.media import VideoProcessingStatus, VideoVariantType
from app.modules.media.domain.ports import (
    VideoStorage,
)
from app.modules.media.application.retry_processing import (
    RetryProcessingError,
    RetryVideoNotFoundError,
    RetryVideoProcessing,
    VideoAlreadyProcessedError,
    VideoNotFailedError,
)
from app.modules.media.application.errors import ImageTooLargeError, UnsupportedImageError
from app.modules.media.application.thumbnails import (
    RequestThumbnail,
    ThumbnailClipNotFoundError,
    ThumbnailClipNotReadyError,
    ThumbnailInstantError,
    ThumbnailPermissionError,
    ThumbnailRequestError,
)
from app.modules.media.wiring import (
    get_request_thumbnail,
    get_retry_video_processing,
    get_video_storage,
)
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.entrypoints.schemas import VideoDetailResponse
from app.modules.videos.wiring import get_get_video, get_get_video_by_link, get_grant_of_link
from app.shared.infrastructure.logging import get_logger


_RETRY_ERROR_STATUS = {
    RetryVideoNotFoundError: status.HTTP_404_NOT_FOUND,
    VideoAlreadyProcessedError: status.HTTP_409_CONFLICT,
    VideoNotFailedError: status.HTTP_409_CONFLICT,
}

router = APIRouter(tags=["videos"])
logger = get_logger(__name__)


def _get_accessible_video(
    video_id: UUID, current_user: Actor | None, get_video_use_case: GetVideo, action: Action = Action.VIEW
):
    try:
        return get_video_use_case.execute(video_id, current_user, action)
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
    video = _get_accessible_video(video_id, current_user, get_video_use_case, Action.DOWNLOAD)
    return _download_response(video, video_storage)


def _download_response(video, video_storage: VideoStorage) -> FileResponse:
    original_path = video_storage.get_original_path(video.id)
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
    return _stream_response(video, variant_type, video_storage)


def _stream_response(video, variant_type: VideoVariantType, video_storage: VideoStorage) -> FileResponse:
    video_id = video.id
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
    return _clip_response(video, video_storage, prefer_original_h264=prefer_original_h264)


def _clip_response(video, video_storage: VideoStorage, *, prefer_original_h264: bool = True) -> FileResponse:
    video_id = video.id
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
    video = _get_accessible_video(video_id, current_user, get_video_use_case)
    return _thumbnail_response(video, video_storage)


def _thumbnail_response(video, video_storage: VideoStorage) -> FileResponse:
    video_id = video.id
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
    retry_processing: RetryVideoProcessing = Depends(get_retry_video_processing),
) -> VideoDetailResponse:
    try:
        reset_video = retry_processing.execute(video_id, current_user)
    except RetryProcessingError as error:
        raise HTTPException(status_code=_RETRY_ERROR_STATUS[type(error)], detail=str(error)) from None

    return VideoDetailResponse.from_domain(
        reset_video,
        current_user=current_user,
        is_favorite=False,
        reaction_counts={},
    )


# The files of a temporary link (B-069, decision 28b): the same answers, with the link instead of the ACL.
# Every failure of the link is one 404, which does not say whether the clip exists.


def _linked_video(grant: LinkGrant, current_user: Actor | None, get_video_use_case: GetVideo, action: Action):
    if grant.clip_id is not None:
        try:
            return get_video_use_case.execute(grant.clip_id, current_user, action)
        except (VideoNotFoundError, VideoPermissionError):
            pass
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")


@router.get("/links/{code}/stream")
def stream_linked_video(
    variant_type: VideoVariantType = Query(default=VideoVariantType.LOW_H264),
    current_user: Actor | None = Depends(get_optional_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    get_video_use_case: GetVideo = Depends(get_get_video_by_link),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    video = _linked_video(grant, current_user, get_video_use_case, Action.VIEW)
    return _stream_response(video, variant_type, video_storage)


@router.get("/links/{code}/thumbnail")
def linked_video_thumbnail(
    current_user: Actor | None = Depends(get_optional_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    get_video_use_case: GetVideo = Depends(get_get_video_by_link),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    video = _linked_video(grant, current_user, get_video_use_case, Action.VIEW)
    return _thumbnail_response(video, video_storage)


@router.get("/links/{code}/download")
def download_linked_video(
    current_user: Actor | None = Depends(get_optional_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    get_video_use_case: GetVideo = Depends(get_get_video_by_link),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    video = _linked_video(grant, current_user, get_video_use_case, Action.DOWNLOAD)
    return _download_response(video, video_storage)


@router.get("/links/{code}/clip")
def linked_clip_video(
    current_user: Actor | None = Depends(get_optional_current_actor),
    grant: LinkGrant = Depends(get_grant_of_link),
    get_video_use_case: GetVideo = Depends(get_get_video_by_link),
    video_storage: VideoStorage = Depends(get_video_storage),
) -> FileResponse:
    """The MP4 alone, to paste in Discord or a player: needs «embed» (phase A answer)."""
    video = _linked_video(grant, current_user, get_video_use_case, Action.EMBED)
    return _clip_response(video, video_storage)


# Changing the thumbnail (B-074, decision 36): the worker makes it; these routes only ask for it.

_THUMBNAIL_ERROR_STATUS = {
    ThumbnailClipNotFoundError: status.HTTP_404_NOT_FOUND,
    ThumbnailPermissionError: status.HTTP_403_FORBIDDEN,
    ThumbnailClipNotReadyError: status.HTTP_409_CONFLICT,
    ThumbnailInstantError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    ImageTooLargeError: status.HTTP_413_CONTENT_TOO_LARGE,
    UnsupportedImageError: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
}


class ThumbnailInstantRequest(BaseModel):
    at_seconds: float = Field(ge=0)


class ThumbnailRequestResponse(BaseModel):
    request_id: UUID
    thumbnail_status: str = "pending"


async def _thumbnail_request(call) -> ThumbnailRequestResponse:
    try:
        requested = await run_in_threadpool(call)
    except (ThumbnailRequestError, ImageTooLargeError, UnsupportedImageError) as error:
        raise HTTPException(status_code=_THUMBNAIL_ERROR_STATUS[type(error)], detail=str(error)) from None
    return ThumbnailRequestResponse(request_id=requested.request_id)


@router.put("/videos/{video_id}/thumbnail", status_code=status.HTTP_202_ACCEPTED, response_model=ThumbnailRequestResponse)
async def change_video_thumbnail(
    video_id: UUID,
    request: Request,
    current_user: Actor = Depends(get_current_actor),
    request_thumbnail: RequestThumbnail = Depends(get_request_thumbnail),
) -> ThumbnailRequestResponse:
    """A frame (JSON ``{"at_seconds": …}``) or an image (multipart, field ``image``). 202: the worker does it."""
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        image = form.get("image")
        if image is None or isinstance(image, str):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="image is required")
        try:
            return await _thumbnail_request(lambda: request_thumbnail.from_image(video_id, current_user, image.file))
        finally:
            await image.close()
    if content_type.startswith("application/json"):
        try:
            body = ThumbnailInstantRequest.model_validate_json(await request.body())
        except ValidationError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error.errors(include_url=False)
            ) from None
        return await _thumbnail_request(lambda: request_thumbnail.at_instant(video_id, current_user, body.at_seconds))
    raise HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Send JSON with at_seconds, or multipart with image"
    )


@router.delete("/videos/{video_id}/thumbnail", status_code=status.HTTP_202_ACCEPTED, response_model=ThumbnailRequestResponse)
async def reset_video_thumbnail(
    video_id: UUID,
    current_user: Actor = Depends(get_current_actor),
    request_thumbnail: RequestThumbnail = Depends(get_request_thumbnail),
) -> ThumbnailRequestResponse:
    """Back to the default: the frame at the instant of «Configuración» › Miniaturas."""
    return await _thumbnail_request(lambda: request_thumbnail.reset(video_id, current_user))
