"""Measure the files of every clip (B-077)."""

from app.modules.media.domain.ports import VideoStorage
from app.modules.videos.public import ClipProcessing, VideoProcessingStatus
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class MeasureClipFiles:
    """Why it exists:
        Each change of a clip's files measures them again, but clips older
        than the column have no figure until this runs once. It saves clip by
        clip, so it can run with the instance working, be cut short and be
        repeated.
    """

    def __init__(self, clips: ClipProcessing, storage: VideoStorage, unit_of_work: UnitOfWork) -> None:
        self.clips = clips
        self.storage = storage
        self.unit_of_work = unit_of_work

    def execute(self) -> int:
        """Returns how many clips it measured."""
        measured = 0
        for clip_id in self.clips.ids_with_status(VideoProcessingStatus):
            measured += self.clips.measure_files(clip_id, self.storage.size_of)
            self.unit_of_work.commit()
        logger.info("Clip files measured clips=%s", measured)
        return measured
