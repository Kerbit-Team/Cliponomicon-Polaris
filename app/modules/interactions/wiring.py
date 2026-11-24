from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.interactions.application.favorite_video import FavoriteVideo
from app.modules.interactions.application.react_to_video import ReactToVideo
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.interactions.infrastructure.repository import SqlAlchemyInteractionRepository
from app.modules.videos.domain.ports import VideoRepository
from app.modules.videos.wiring import get_video_repository
from app.shared.infrastructure.db.session import get_db


def get_interaction_repository(db: Session = Depends(get_db)) -> InteractionRepository:
    return SqlAlchemyInteractionRepository(db)


def get_favorite_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
) -> FavoriteVideo:
    return FavoriteVideo(video_repository, interaction_repository)


def get_react_to_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
) -> ReactToVideo:
    return ReactToVideo(video_repository, interaction_repository)
