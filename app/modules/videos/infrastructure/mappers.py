from uuid import UUID

from app.modules.videos.domain.video import Video, VideoAspectRatio, VideoCreate, VideoProcessingStatus
from app.modules.videos.infrastructure.models import VideoModel


def video_model_to_domain(model: VideoModel) -> Video:
    return Video(
        id=UUID(model.id),
        owner_id=UUID(model.owner_id),
        title=model.title,
        description=model.description,
        original_filename=model.original_filename,
        edited=model.edited,
        edited_at=model.edited_at,
        processing_status=VideoProcessingStatus(model.processing_status),
        width=model.width,
        height=model.height,
        aspect_ratio=(
            VideoAspectRatio(model.aspect_ratio)
            if model.aspect_ratio is not None
            else None
        ),
        duration_seconds=model.duration_seconds,
        source_created_at=model.source_created_at,
        thumbnail_path=model.thumbnail_path,
        favorite_count=model.favorite_count,
        category_ids=[UUID(assignment.category_id) for assignment in model.category_assignments],
        tag_ids=[UUID(assignment.tag_id) for assignment in model.tag_assignments],
        created_at=model.created_at,
        updated_at=model.updated_at,
        thumbnail_status=model.thumbnail_status,
        thumbnail_error=model.thumbnail_error,
        thumbnail_request_id=UUID(model.thumbnail_request_id) if model.thumbnail_request_id else None,
        thumbnail_version=model.thumbnail_version,
        storage_bytes=model.storage_bytes,
    )


def video_create_to_model(video: VideoCreate) -> VideoModel:
    model = VideoModel(
        owner_id=str(video.owner_id),
        title=video.title,
        description=video.description,
        original_filename=video.original_filename,
        edited=video.edited,
        source_created_at=video.source_created_at,
        storage_bytes=video.storage_bytes,
    )
    if video.id is not None:
        model.id = str(video.id)

    return model


