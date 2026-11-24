from uuid import UUID

from app.modules.media.domain.media import VideoProcessingError, VideoVariant, VideoVariantType
from app.modules.media.infrastructure.models import VideoProcessingErrorModel, VideoVariantModel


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
