from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.shared.domain.actor import Actor
from app.modules.videos.application.errors import VideoNotFoundError, VideoPermissionError, check_catalog_references
from app.modules.videos.domain.ports import CatalogReferences, VideoRepository
from app.modules.videos.domain.video import Video, can_edit_video
from app.shared.domain.unit_of_work import UnitOfWork


@dataclass(frozen=True)
class UpdateVideoCommand:
    video_id: UUID
    title: str | None = None
    description: str | None = None
    edited: bool | None = None
    category_ids: list[UUID] | None = None
    tag_ids: list[UUID] | None = None
    source_created_at: datetime | None = None
    source_created_at_set: bool = False


class UpdateVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        unit_of_work: UnitOfWork,
        catalog: CatalogReferences | None = None,
    ) -> None:
        self.video_repository = video_repository
        self.unit_of_work = unit_of_work
        self.catalog = catalog

    def execute(self, command: UpdateVideoCommand, current_user: Actor) -> Video:
        video = self.video_repository.get_by_id(command.video_id)

        if video is None:
            raise VideoNotFoundError

        if not can_edit_video(video, current_user):
            raise VideoPermissionError
        check_catalog_references(self.catalog, command.category_ids, command.tag_ids)

        updated_video = self.video_repository.update_metadata(
            command.video_id,
            title=command.title,
            description=command.description,
            edited=command.edited,
            category_ids=command.category_ids,
            tag_ids=command.tag_ids,
            source_created_at=command.source_created_at,
            source_created_at_set=command.source_created_at_set,
        )
        if updated_video is None:
            raise VideoNotFoundError

        updated_video.announce_updated()
        self.unit_of_work.track(updated_video)
        self.unit_of_work.commit()

        return updated_video
