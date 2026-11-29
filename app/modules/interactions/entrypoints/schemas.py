from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.interactions.application.views import MAX_IDS_PER_REQUEST
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.interactions.domain.views import MAX_DEVICE_LENGTH, ViewOrigin


class VideoReactionCountResponse(BaseModel):
    type: str
    count: int


class VideoReactionResponse(BaseModel):
    id: UUID
    video_id: UUID
    user_id: UUID
    reaction_type: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, reaction: VideoReaction) -> "VideoReactionResponse":
        return cls(
            id=reaction.id,
            video_id=reaction.video_id,
            user_id=reaction.user_id,
            reaction_type=reaction.reaction_type,
            created_at=reaction.created_at,
            updated_at=reaction.updated_at,
        )


class VideoReactionRequest(BaseModel):
    reaction_type: str = Field(min_length=1, max_length=32)

    @field_validator("reaction_type", mode="before")
    @classmethod
    def reaction_type_must_not_be_blank(cls, value: str) -> str:
        reaction_type = value.strip()
        if not reaction_type:
            raise ValueError("reaction_type cannot be blank")
        return reaction_type


class VideoViewRequest(BaseModel):
    """A playback that starts (B-070, decision 33)."""

    origin: ViewOrigin
    device: str | None = Field(default=None, max_length=MAX_DEVICE_LENGTH)


class LinkViewRequest(BaseModel):
    """A playback through a temporary link: the origin is always ``link``."""

    device: str | None = Field(default=None, max_length=MAX_DEVICE_LENGTH)


class MarkSeenRequest(BaseModel):
    """Mark several clips as seen: a list of ids, or ``all`` (every clip the user may see now)."""

    video_ids: list[UUID] | None = Field(default=None, max_length=MAX_IDS_PER_REQUEST)
    all: bool = False

    @model_validator(mode="after")
    def ids_or_all(self) -> "MarkSeenRequest":
        if (self.video_ids is not None) == self.all:
            raise ValueError("give video_ids or all=true, not both")
        return self


class MarkSeenResponse(BaseModel):
    marked: int
    skipped: int  # ids that do not exist or that the user may not see


class CommentRequest(BaseModel):
    """The text of a comment; its maximum is a setting, checked by the use case (B-071)."""

    text: str = Field(max_length=10000)


class CommentAuthorResponse(BaseModel):
    id: UUID
    username: str | None  # None if the account is gone


class CommentResponse(BaseModel):
    id: UUID
    video_id: UUID
    author: CommentAuthorResponse
    text: str | None  # None once deleted: it keeps its place as «comentario eliminado»
    created_at: datetime
    edited_at: datetime | None
    deleted: bool
    deleted_at: datetime | None
    can_edit: bool
    can_delete: bool

    @classmethod
    def from_domain(cls, comment, *, usernames: dict, actor, clip_owner_id) -> "CommentResponse":
        return cls(
            id=comment.id,
            video_id=comment.video_id,
            author=CommentAuthorResponse(id=comment.author_id, username=usernames.get(comment.author_id)),
            text=None if comment.deleted else comment.text,
            created_at=comment.created_at,
            edited_at=comment.edited_at,
            deleted=comment.deleted,
            deleted_at=comment.deleted_at,
            can_edit=actor is not None and comment.can_edit(actor),
            can_delete=actor is not None and not comment.deleted and comment.can_delete(actor, clip_owner_id),
        )


class CommentListResponse(BaseModel):
    items: list[CommentResponse]
    total: int
    limit: int
    offset: int
