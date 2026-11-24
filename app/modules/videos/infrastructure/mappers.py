from uuid import UUID

from app.modules.catalog.infrastructure.mappers import (
    video_category_model_to_domain,
    video_tag_model_to_domain,
)
from app.modules.videos.domain.video import (
    Video,
    VideoAspectRatio,
    VideoCreate,
    VideoOwner,
    VideoProcessingError,
    VideoProcessingStatus,
    VideoVariant,
    VideoVariantType,
)
from app.modules.videos.infrastructure.models import (
    VideoModel,
    VideoProcessingErrorModel,
    VideoVariantModel,
)


def video_model_to_domain(model: VideoModel) -> Video:
    categories = [
        video_category_model_to_domain(assignment.category)
        for assignment in model.category_assignments
    ]
    tags = [video_tag_model_to_domain(assignment.tag) for assignment in model.tag_assignments]
    variants = [video_variant_model_to_domain(variant) for variant in model.variants]
    latest_processing_error = (
        video_processing_error_model_to_domain(model.processing_errors[-1])
        if model.processing_errors
        else None
    )

    return Video(
        id=UUID(model.id),
        owner_id=UUID(model.owner_id),
        owner=(
            VideoOwner(
                id=UUID(model.owner.id),
                username=model.owner.username,
                display_name=model.owner.display_name,
            )
            if model.owner is not None
            else None
        ),
        title=model.title,
        description=model.description,
        original_filename=model.original_filename,
        is_registered_only=model.is_registered_only,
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
        variants=variants,
        latest_processing_error=latest_processing_error,
        favorite_count=model.favorite_count,
        categories=categories,
        tags=tags,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def video_create_to_model(video: VideoCreate) -> VideoModel:
    model = VideoModel(
        owner_id=str(video.owner_id),
        title=video.title,
        description=video.description,
        original_filename=video.original_filename,
        is_registered_only=video.is_registered_only,
        edited=video.edited,
        source_created_at=video.source_created_at,
    )
    if video.id is not None:
        model.id = str(video.id)

    return model


def video_variant_model_to_domain(model: VideoVariantModel) -> VideoVariant:
    return VideoVariant(
        id=UUID(model.id),
        video_id=UUID(model.video_id),
        variant_type=VideoVariantType(model.variant_type),
        codec=model.codec,
        container=model.container,
        width=model.width,
        height=model.height,
        bitrate_kbps=model.bitrate_kbps,
        size_bytes=model.size_bytes,
        path=model.path,
        created_at=model.created_at,
    )


def video_processing_error_model_to_domain(
    model: VideoProcessingErrorModel,
) -> VideoProcessingError:
    return VideoProcessingError(
        id=UUID(model.id),
        video_id=UUID(model.video_id),
        attempt=model.attempt,
        error_type=model.error_type,
        error_message=model.error_message,
        job_id=model.job_id,
        duration_ms=model.duration_ms,
        created_at=model.created_at,
    )
