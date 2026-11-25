from collections.abc import Callable
from uuid import UUID

from app.shared.domain.actor import Actor
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError
from app.modules.interactions.application.errors import VideoReactionLimitError
from app.modules.interactions.domain.ports import InteractionRepository
from app.modules.videos.domain.ports import VideoRepository
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.videos.domain.video import can_favorite_or_react_to_video
from app.shared.domain.unit_of_work import UnitOfWork


class ReactToVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        interaction_repository: InteractionRepository,
        unit_of_work: UnitOfWork,
        max_reactions_per_user: Callable[[], int],
    ) -> None:
        self.video_repository = video_repository
        self.interaction_repository = interaction_repository
        self.unit_of_work = unit_of_work
        # Read on every call: the owner can change it from the backoffice at any time.
        self.max_reactions_per_user = max_reactions_per_user

    def get_counts(self, video_id: UUID, current_user: Actor | None) -> dict[str, int]:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_favorite_or_react_to_video(video, current_user):
            if current_user is None and not video.is_registered_only:
                return self.interaction_repository.get_reaction_counts(video_id)
            raise VideoPermissionError

        return self.interaction_repository.get_reaction_counts(video_id)

    def set(
        self,
        video_id: UUID,
        reaction_type: str,
        current_user: Actor,
    ) -> VideoReaction:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_favorite_or_react_to_video(video, current_user):
            raise VideoPermissionError

        reaction_count = self.interaction_repository.count_user_reactions(
            video_id,
            current_user.id,
        )
        has_reaction = self.interaction_repository.has_user_reaction(
            video_id,
            current_user.id,
            reaction_type,
        )
        limit = self.max_reactions_per_user()
        if reaction_count >= limit and not has_reaction:
            raise VideoReactionLimitError(limit)

        if has_reaction:
            reaction = self.interaction_repository.set_reaction(
                video_id,
                current_user.id,
                reaction_type,
            )
            self.unit_of_work.commit()
            return reaction

        reaction = self.interaction_repository.set_reaction(
            video_id,
            current_user.id,
            reaction_type,
        )
        self.unit_of_work.commit()
        return reaction

    def remove(self, video_id: UUID, current_user: Actor) -> None:
        video = self.video_repository.get_by_id(video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_favorite_or_react_to_video(video, current_user):
            raise VideoPermissionError

        self.interaction_repository.remove_reaction(video_id, current_user.id)
        self.unit_of_work.commit()
