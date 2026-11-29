from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.modules.access.public import CheckAccess
from app.modules.media.public import VideoProcessingStatus
from app.shared.domain.actor import Actor
from app.modules.videos.domain.ports import (
    VIDEO_LIST_DEFAULT_SORT_BY,
    VIDEO_LIST_DEFAULT_SORT_DIRECTION,
    VideoListFilters,
    VideoListResult,
    VideoRepository,
)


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
    def __init__(self, video_repository: VideoRepository, check_access: CheckAccess) -> None:
        self.video_repository = video_repository
        self.check_access = check_access

    def execute(
        self,
        query: ListVideosQuery,
        current_user: Actor | None,
    ) -> VideoListResult:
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
                seen_by=current_user.id if current_user is not None and query.seen is not None else None,
                seen=query.seen if current_user is not None else None,
                sort_by=query.sort_by,
                sort_direction=query.sort_direction,
            ),
            limit=query.limit,
            offset=query.offset,
        )
