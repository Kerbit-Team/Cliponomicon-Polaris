from uuid import UUID

from app.shared.domain.actor import Actor
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.videos.domain.ports import VideoListResult, VideoRepository
from app.modules.videos.domain.video import can_favorite_or_react_to_video
from app.shared.domain.unit_of_work import UnitOfWork


class FavoriteVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        interaction_repository: InteractionRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.video_repository = video_repository
        self.interaction_repository = interaction_repository
        self.unit_of_work = unit_of_work

    def add(self, video_id: UUID, current_user: Actor) -> None:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_favorite_or_react_to_video(video, current_user):
            raise VideoPermissionError

        self.interaction_repository.add_favorite(video_id, current_user.id)
        self.unit_of_work.commit()

    def remove(self, video_id: UUID, current_user: Actor) -> None:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_favorite_or_react_to_video(video, current_user):
            raise VideoPermissionError

        self.interaction_repository.remove_favorite(video_id, current_user.id)
        self.unit_of_work.commit()

    def list_user_favorites(
        self,
        current_user: Actor,
        *,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        return self.interaction_repository.list_favorites(
            user_id=current_user.id,
            limit=limit,
            offset=offset,
        )
