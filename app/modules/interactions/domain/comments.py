"""Comments on a clip (B-071, decision 34): linear, edited with a date, deleted logically."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.shared.domain.actor import Actor, Role, has_role_at_least


class CommentLengthError(ValueError):
    """The text is empty or longer than the maximum of «Configuración» › Interacciones, once trimmed."""

    def __init__(self, max_length: int) -> None:
        super().__init__(f"A comment must have between 1 and {max_length} characters")
        self.max_length = max_length


def comment_text(text: str, max_length: int) -> str:
    """The text as it is stored: without spaces at the ends, between 1 and ``max_length`` characters."""
    trimmed = text.strip()
    if not 1 <= len(trimmed) <= max_length:
        raise CommentLengthError(max_length)
    return trimmed


@dataclass(frozen=True)
class VideoComment:
    id: UUID
    video_id: UUID
    author_id: UUID
    text: str
    created_at: datetime
    parent_id: UUID | None = None  # ready for replies; unused in V2 (decision 34)
    edited_at: datetime | None = None
    deleted_at: datetime | None = None
    deleted_by: UUID | None = None

    @property
    def deleted(self) -> bool:
        return self.deleted_at is not None

    def can_edit(self, actor: Actor) -> bool:
        """Only the author edits, and never a deleted comment (decision 34)."""
        return not self.deleted and actor.id == self.author_id

    def can_delete(self, actor: Actor, clip_owner_id: UUID) -> bool:
        """The author, the owner of the clip and the admins delete (decision 34)."""
        return actor.id in (self.author_id, clip_owner_id) or has_role_at_least(actor.role, Role.ADMIN)


@dataclass(frozen=True)
class CommentPage:
    items: list[VideoComment]
    total: int
