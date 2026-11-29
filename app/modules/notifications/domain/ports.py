"""What notifications needs: the deliveries it keeps, the Discord channel and the clips of videos."""

from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID

from app.modules.notifications.domain.deliveries import Delivery, DeliveryKind
from app.modules.notifications.domain.share import ShareCard


class DeliveryRepository(ABC):
    @abstractmethod
    def find(self, kind: DeliveryKind, subject: str) -> Delivery | None: ...

    @abstractmethod
    def record(self, delivery: Delivery) -> None:
        """Insert or replace the delivery of that kind and subject (no commit)."""


class DiscordError(Exception):
    """The webhook did not take the message; a temporary failure, retried by the orchestrator."""


class DiscordChannel(ABC):
    @abstractmethod
    def post(self, webhook_url: str, content: str) -> None:
        """Post ``content`` without pinging anyone. Raises DiscordError."""


class ShareableClips(ABC):
    """The clips of videos as they may be shown outside: ready, and viewable and embeddable by anyone."""

    @abstractmethod
    def card(self, clip_id: UUID) -> ShareCard | None:
        """None for a clip that does not exist, is not ready, or an anonymous visitor may not view and embed."""

    @abstractmethod
    def video_file(self, clip_id: UUID) -> Path | None:
        """The H.264 file to embed; None when the clip has no card."""

    @abstractmethod
    def thumbnail_file(self, clip_id: UUID) -> Path | None:
        """The thumbnail; None when the clip has no card."""
