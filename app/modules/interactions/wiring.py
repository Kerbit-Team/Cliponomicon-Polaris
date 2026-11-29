from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.public import CheckAccess
from app.modules.access.wiring import get_check_access
from app.modules.interactions.application.favorite_video import FavoriteVideo
from app.modules.interactions.application.react_to_video import ReactToVideo
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.interactions.public import InteractionsSettings
from app.modules.interactions.infrastructure.repository import SqlAlchemyInteractionRepository
from app.modules.videos.domain.ports import VideoRepository
from app.modules.settings.public import read_settings
from app.modules.videos.wiring import get_video_repository
from app.shared.infrastructure.db.session import get_db
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.wiring import get_unit_of_work


def get_interaction_repository(db: Session = Depends(get_db)) -> InteractionRepository:
    return SqlAlchemyInteractionRepository(db)


def get_favorite_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
) -> FavoriteVideo:
    return FavoriteVideo(video_repository, interaction_repository, unit_of_work, check_access)


def get_react_to_video(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
) -> ReactToVideo:
    return ReactToVideo(
        video_repository,
        interaction_repository,
        unit_of_work,
        lambda: read_settings(InteractionsSettings).max_reactions_per_user,
        check_access,
    )
