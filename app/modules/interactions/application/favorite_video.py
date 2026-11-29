from uuid import UUID

from app.shared.domain.actor import Actor
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.videos.domain.ports import VideoListResult, VideoRepository
from app.modules.access.public import Action, CheckAccess
from app.modules.videos.public import clip_facts
from app.shared.domain.unit_of_work import UnitOfWork


class FavoriteVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        interaction_repository: InteractionRepository,
        unit_of_work: UnitOfWork,
        check_access: CheckAccess,
    ) -> None:
        self.video_repository = video_repository
        self.interaction_repository = interaction_repository
        self.unit_of_work = unit_of_work
        self.check_access = check_access

    def add(self, video_id: UUID, current_user: Actor) -> None:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not self.check_access.can(current_user, Action.INTERACT, clip_facts(video)):
            raise VideoPermissionError

        self.interaction_repository.add_favorite(video_id, current_user.id)
        self.unit_of_work.commit()

    def remove(self, video_id: UUID, current_user: Actor) -> None:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not self.check_access.can(current_user, Action.INTERACT, clip_facts(video)):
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
            access=self.check_access.view_filter(current_user),
            limit=limit,
            offset=offset,
        )
