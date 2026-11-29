from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.modules.access.public import ViewFilter
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.videos.domain.ports import VideoListResult


class InteractionRepository(ABC):
    @abstractmethod
    def add_favorite(self, video_id: UUID, user_id: UUID) -> None:
        pass

    @abstractmethod
    def remove_favorite(self, video_id: UUID, user_id: UUID) -> None:
        pass

    @abstractmethod
    def list_favorites(
        self,
        *,
        user_id: UUID,
        access: ViewFilter | None,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        """The user's favorites that ``access`` lets through (the ACL, B-068), newest first."""

    @abstractmethod
    def is_favorite(self, video_id: UUID, user_id: UUID) -> bool:
        pass

    @abstractmethod
    def set_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> VideoReaction:
        pass

    @abstractmethod
    def remove_reaction(self, video_id: UUID, user_id: UUID) -> None:
        pass

    @abstractmethod
    def count_user_reactions(self, video_id: UUID, user_id: UUID) -> int:
        pass

    @abstractmethod
    def has_user_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> bool:
        pass

    @abstractmethod
    def get_reaction_counts(self, video_id: UUID) -> dict[str, int]:
        pass
