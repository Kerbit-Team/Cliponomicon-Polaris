from dataclasses import dataclass, field
from datetime import datetime
from typing import BinaryIO
from uuid import UUID, uuid4

from app.modules.videos.domain.ports import VideoRepository
from app.modules.media.domain.ports import VideoStorage
from app.modules.videos.domain.video import Video, VideoCreate
from app.shared.domain.unit_of_work import UnitOfWork


@dataclass(frozen=True)
class UploadVideoCommand:
    owner_id: UUID
    title: str
    description: str
    original_filename: str
    content_type: str | None
    file: BinaryIO
    is_registered_only: bool = False
    edited: bool = False
    source_created_at: datetime | None = None
    category_ids: list[UUID] = field(default_factory=list)
    tag_ids: list[UUID] = field(default_factory=list)


class UploadVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        video_storage: VideoStorage,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.video_repository = video_repository
        self.video_storage = video_storage
        self.unit_of_work = unit_of_work

    def execute(self, command: UploadVideoCommand) -> Video:
        video_id = uuid4()
        self.video_storage.save_original(
            video_id=video_id,
            original_filename=command.original_filename,
            content_type=command.content_type,
            file=command.file,
        )

        try:
            video = self.video_repository.create(
                VideoCreate(
                    id=video_id,
                    owner_id=command.owner_id,
                    title=command.title,
                    description=command.description,
                    original_filename=command.original_filename,
                    is_registered_only=command.is_registered_only,
                    edited=command.edited,
                    source_created_at=command.source_created_at,
                    category_ids=command.category_ids,
                    tag_ids=command.tag_ids,
                )
            )
            video.announce_created()
            self.unit_of_work.track(video)
            self.unit_of_work.commit()
            return video
        except Exception:
            self.unit_of_work.rollback()
            self.video_storage.delete_original(video_id)
            raise
