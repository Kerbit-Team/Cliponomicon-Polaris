from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.public import CheckAccess, LinkGrant
from app.modules.access.wiring import get_check_access, get_link_grant
from app.modules.interactions.application.favorite_video import FavoriteVideo
from app.modules.interactions.application.react_to_video import ReactToVideo
from app.modules.interactions.application.views import TrackViews
from app.modules.interactions.domain.ports import ClipLookup, InteractionRepository, ViewRepository
from app.modules.interactions.public import InteractionsSettings
from app.modules.interactions.infrastructure.repository import SqlAlchemyInteractionRepository, SqlAlchemyViewRepository
from app.modules.videos.domain.ports import VideoRepository
from app.modules.settings.public import read_settings
from app.modules.videos.wiring import get_video_repository
from app.shared.infrastructure.db.session import get_db
from app.shared.infrastructure.db.types import utc_now
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.wiring import get_unit_of_work


def get_interaction_repository(db: Session = Depends(get_db)) -> InteractionRepository:
    return SqlAlchemyInteractionRepository(db)


class _VideosClipLookup(ClipLookup):
    """``ClipLookup`` over the videos repository (wiring may use any module)."""

    def __init__(self, videos: VideoRepository) -> None:
        self.videos = videos

    def facts(self, video_id):
        from app.modules.videos.public import clip_facts

        video = self.videos.get_by_id(video_id)
        return clip_facts(video) if video is not None else None


def get_view_repository(db: Session = Depends(get_db)) -> ViewRepository:
    return SqlAlchemyViewRepository(db)


def get_track_views(
    video_repository: VideoRepository = Depends(get_video_repository),
    views: ViewRepository = Depends(get_view_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    check_access: CheckAccess = Depends(get_check_access),
) -> TrackViews:
    return TrackViews(_VideosClipLookup(video_repository), views, unit_of_work, check_access, utc_now)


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


# Through a temporary link (B-069): the same use cases, asking the link's grant instead of the ACL.
get_grant_of_link = get_link_grant  # the routes reach access's dependency through this wiring


def get_favorite_video_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
) -> FavoriteVideo:
    return FavoriteVideo(video_repository, interaction_repository, unit_of_work, grant)


def get_react_to_video_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    interaction_repository: InteractionRepository = Depends(get_interaction_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
) -> ReactToVideo:
    return ReactToVideo(
        video_repository,
        interaction_repository,
        unit_of_work,
        lambda: read_settings(InteractionsSettings).max_reactions_per_user,
        grant,
    )


def get_track_views_by_link(
    video_repository: VideoRepository = Depends(get_video_repository),
    views: ViewRepository = Depends(get_view_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    grant: LinkGrant = Depends(get_link_grant),
) -> TrackViews:
    return TrackViews(_VideosClipLookup(video_repository), views, unit_of_work, grant, utc_now)
