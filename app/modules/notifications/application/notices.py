"""Discord notices: a clip that became ready, and the day's carousel (B-079, decision 43)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.modules.notifications.domain.deliveries import Delivery, DeliveryKind, DeliveryStatus
from app.modules.notifications.domain.ports import DeliveryRepository, DiscordChannel, DiscordError, ShareableClips
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class DiscordConfig:
    """What the notices need from Configuración › Discord, read for each order."""

    enabled: bool
    clip_webhook_url: str | None
    carousel_webhook_url: str | None
    public_base_url: str | None


def share_url(base_url: str, clip_id: UUID) -> str:
    return f"{base_url.rstrip('/')}/share/{clip_id}"


class Notices:
    """Why it exists:
        B-046: never more than one notice per clip, and one carousel message
        per day, even when a clip is processed again or an order repeats.
        Each notice ends in a delivery (sent, failed or skipped with its
        reason), and a clip or day that has one is not announced again. A
        notice that failed is retried by the orchestrator; on the last
        attempt it is recorded as failed. The delivery is written after the
        post: a worker dying in between may send it twice.

    Raises:
        DiscordError: the webhook failed (temporary).
    """

    def __init__(
        self,
        deliveries: DeliveryRepository,
        clips: ShareableClips,
        channel: DiscordChannel,
        unit_of_work: UnitOfWork,
        config: Callable[[], DiscordConfig],
        now: Callable[[], datetime],
    ) -> None:
        self.deliveries = deliveries
        self.clips = clips
        self.channel = channel
        self.unit_of_work = unit_of_work
        self.config = config
        self.now = now

    def clip_ready(self, clip_id: UUID, last_attempt: bool = True) -> DeliveryStatus | None:
        subject = str(clip_id)
        if self.deliveries.find(DeliveryKind.CLIP_READY, subject) is not None:
            logger.info("Clip notice skipped reason=already_done video_id=%s", clip_id)
            return None
        config = self.config()
        card = self.clips.card(clip_id)
        reason = self._missing(config, config.clip_webhook_url) or (None if card is not None else "not_public")
        if reason is not None:
            return self._finish(DeliveryKind.CLIP_READY, subject, DeliveryStatus.SKIPPED, reason)
        content = f"{card.owner_name} ha subido un clip\n{share_url(config.public_base_url, clip_id)}"
        return self._send(DeliveryKind.CLIP_READY, subject, config.clip_webhook_url, content, last_attempt)

    def carousel(self, day: date, clip_ids: list[UUID], last_attempt: bool = True) -> DeliveryStatus | None:
        subject = day.isoformat()
        if self.deliveries.find(DeliveryKind.CAROUSEL, subject) is not None:
            logger.info("Carousel notice skipped reason=already_done day=%s", day)
            return None
        config = self.config()
        shown = [clip_id for clip_id in clip_ids if self.clips.card(clip_id) is not None]
        reason = self._missing(config, config.carousel_webhook_url) or (None if shown else "empty")
        if reason is not None:
            return self._finish(DeliveryKind.CAROUSEL, subject, DeliveryStatus.SKIPPED, reason)
        lines = [f"Carrusel del {day.strftime('%d/%m/%Y')}"]
        lines += [share_url(config.public_base_url, clip_id) for clip_id in shown]
        return self._send(DeliveryKind.CAROUSEL, subject, config.carousel_webhook_url, "\n".join(lines), last_attempt)

    @staticmethod
    def _missing(config: DiscordConfig, webhook_url: str | None) -> str | None:
        if not config.enabled:
            return "disabled"
        if not webhook_url:
            return "missing_webhook_url"
        if not config.public_base_url:
            return "missing_public_base_url"
        return None

    def _send(self, kind, subject, webhook_url, content, last_attempt) -> DeliveryStatus:
        try:
            self.channel.post(webhook_url, content)
        except DiscordError as error:
            if last_attempt:
                self._finish(kind, subject, DeliveryStatus.FAILED, str(error)[:255])
            raise
        return self._finish(kind, subject, DeliveryStatus.SENT, None)

    def _finish(self, kind, subject, status, reason) -> DeliveryStatus:
        self.deliveries.record(Delivery(kind, subject, status, reason, self.now()))
        self.unit_of_work.commit()
        logger.info("Discord notice kind=%s subject=%s status=%s reason=%s", kind, subject, status, reason)
        return status
