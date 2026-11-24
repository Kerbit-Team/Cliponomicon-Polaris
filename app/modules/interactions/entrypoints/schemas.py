from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.modules.interactions.domain.interaction import VideoReaction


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
