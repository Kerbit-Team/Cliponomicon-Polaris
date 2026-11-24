from uuid import UUID

from app.modules.interactions.domain.interaction import VideoFavorite, VideoReaction
from app.modules.interactions.infrastructure.models import VideoFavoriteModel, VideoReactionModel


def video_favorite_model_to_domain(model: VideoFavoriteModel) -> VideoFavorite:
    return VideoFavorite(
        id=UUID(model.id),
        video_id=UUID(model.video_id),
        user_id=UUID(model.user_id),
        created_at=model.created_at,
    )


def video_reaction_model_to_domain(model: VideoReactionModel) -> VideoReaction:
    return VideoReaction(
        id=UUID(model.id),
        video_id=UUID(model.video_id),
        user_id=UUID(model.user_id),
        reaction_type=model.reaction_type,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )
