from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.modules.access.public import CheckAccess
from app.shared.domain.actor import Actor
from app.modules.videos.domain.ports import (
    VIDEO_LIST_DEFAULT_SORT_BY,
    VIDEO_LIST_DEFAULT_SORT_DIRECTION,
    InteractionsOfClips,
    VideoListFilters,
    VideoListResult,
    VideoRepository,
)
from app.modules.videos.domain.video import VideoProcessingStatus


@dataclass(frozen=True)
class ListVideosQuery:
    title: str | None = None
    category_ids: list[UUID] | None = None
    tag_ids: list[UUID] | None = None
    owner_id: UUID | None = None
    created_from: date | None = None
    created_to: date | None = None
    edited: bool | None = None
    processing_status: VideoProcessingStatus | None = None
    seen: bool | None = None  # only with a session (B-070); the route refuses it without one
    sort_by: str = VIDEO_LIST_DEFAULT_SORT_BY
    sort_direction: str = VIDEO_LIST_DEFAULT_SORT_DIRECTION
    limit: int = 20
    offset: int = 0


class ListVideos:
    def __init__(
        self,
        video_repository: VideoRepository,
        check_access: CheckAccess,
        interactions: InteractionsOfClips | None = None,  # only the ``seen`` filter needs it
    ) -> None:
        self.video_repository = video_repository
        self.check_access = check_access
        self.interactions = interactions

    def execute(
        self,
        query: ListVideosQuery,
        current_user: Actor | None,
    ) -> VideoListResult:
        seen_ids = None
        if query.seen is not None and current_user is not None:
            if self.interactions is None:
                raise ValueError("the seen filter needs InteractionsOfClips")
            seen_ids = frozenset(self.interactions.seen_ids(current_user.id))
        return self.video_repository.list_visible(
            filters=VideoListFilters(
                title=query.title,
                category_ids=query.category_ids,
                tag_ids=query.tag_ids,
                owner_id=query.owner_id,
                created_from=query.created_from,
                created_to=query.created_to,
                edited=query.edited,
                processing_status=query.processing_status.value if query.processing_status else None,
                access=self.check_access.view_filter(current_user),
                only_ids=seen_ids if query.seen else None,
                except_ids=seen_ids if not query.seen else None,
                sort_by=query.sort_by,
                sort_direction=query.sort_direction,
            ),
            limit=query.limit,
            offset=query.offset,
        )
