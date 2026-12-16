"""The disk the clips take and what is left (B-077)."""

from dataclasses import dataclass

from app.modules.videos.domain.ports import OriginalFiles, VideoRepository


@dataclass(frozen=True)
class StorageUse:
    used_bytes: int
    unmeasured_clips: int  # not in ``used_bytes``: they wait for ``app media measure-files``
    free_bytes: int | None  # None: the disk could not be read


class ReadStorageUse:
    def __init__(self, video_repository: VideoRepository, files: OriginalFiles) -> None:
        self.video_repository = video_repository
        self.files = files

    def execute(self) -> StorageUse:
        """Every clip of the instance, whoever may see it: it is for the backoffice."""
        used, unmeasured = self.video_repository.storage_totals()
        return StorageUse(used, unmeasured, self.files.free_bytes())
