"""Second step of the clip processing flow: tell Discord that a public clip is ready."""

from uuid import UUID

from app.modules.access.public import Action, CheckAccess
from app.modules.media.domain.ports import ClipReadyNotifier, MediaProcessingRepository
from app.modules.videos.public import clip_facts
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class NotifyClipReadyHandler:
    """Why it exists:
        A step of its own, so a Discord failure is retried by the orchestrator
        without transcoding the clip again. A clip deleted meanwhile, one an
        anonymous visitor may not embed (the ACL, decision 43), or one the
        notifier does not announce (not ready, notice off), ends the step
        without sending anything. Running it twice sends the notice
        twice: the order only comes again when the runner died before saving
        its result.

    Raises:
        The notifier's error when the channel fails (temporary).
    """

    def __init__(
        self, media_repository: MediaProcessingRepository, notifier: ClipReadyNotifier, check_access: CheckAccess
    ) -> None:
        self.media_repository = media_repository
        self.notifier = notifier
        self.check_access = check_access

    def execute(self, clip_id: UUID) -> bool:
        video = self.media_repository.get_by_id(clip_id)
        if video is None:
            logger.info("Clip ready notice skipped reason=not_found video_id=%s", clip_id)
            return False
        if not self.check_access.can(None, Action.EMBED, clip_facts(video)):
            # «Embed» needs «view» first, so this also covers a clip anonymous visitors cannot see.
            logger.info("Clip ready notice skipped reason=not_public video_id=%s", clip_id)
            return False
        result = self.notifier.notify_video_ready(video)
        if result.sent:
            logger.info("Clip ready notice sent video_id=%s", clip_id)
        else:
            logger.info("Clip ready notice skipped reason=%s video_id=%s", result.reason, clip_id)
        return result.sent
