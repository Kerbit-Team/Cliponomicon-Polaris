from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass
class VideoFavorite:
    id: UUID
    video_id: UUID
    user_id: UUID
    created_at: datetime


@dataclass
class VideoReaction:
    id: UUID
    video_id: UUID
    user_id: UUID
    reaction_type: str
    created_at: datetime
    updated_at: datetime
