import json
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from app.modules.videos.domain.video import Video
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.domain.ports import ClipReadyNotifier


class DiscordWebhookError(Exception):
    pass


@dataclass(frozen=True)
class DiscordWebhookResult:
    sent: bool
    reason: str | None = None


class DiscordWebhookNotifier(ClipReadyNotifier):
    def __init__(
        self,
        *,
        enabled: bool = False,
        webhook_url: str | None = None,
        public_clip_base_url: str | None = None,
        timeout_seconds: int = 10,
    ) -> None:
        # Values come from DiscordSettings (backoffice); a notifier is built for each job.
        self.enabled = enabled
        self.webhook_url = webhook_url
        self.public_clip_base_url = _valid_base_url(public_clip_base_url)
        self.timeout_seconds = timeout_seconds

    def notify_video_ready(self, video: Video) -> DiscordWebhookResult:
        if not self.enabled:
            return DiscordWebhookResult(sent=False, reason="disabled")
        if not self.webhook_url:
            return DiscordWebhookResult(sent=False, reason="missing_webhook_url")
        if not self.public_clip_base_url:
            return DiscordWebhookResult(sent=False, reason="missing_public_clip_base_url")
        if video.is_registered_only:
            return DiscordWebhookResult(sent=False, reason="registered_only")
        if video.processing_status != VideoProcessingStatus.READY:
            return DiscordWebhookResult(sent=False, reason="not_ready")

        payload = {
            "content": f"@{_video_username(video)}\n{self._clip_url(video)}",
            "allowed_mentions": {"parse": []},
        }
        self._post(payload)
        return DiscordWebhookResult(sent=True)

    def _clip_url(self, video: Video) -> str:
        return f"{self.public_clip_base_url.rstrip('/')}/clip/{video.id}/h264"

    def _post(self, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        request = Request(
            self.webhook_url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Cliponomicon-Polaris/discord-webhook",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                if response.status >= 400:
                    raise DiscordWebhookError(
                        f"Discord webhook returned HTTP {response.status}"
                    )
        except DiscordWebhookError:
            raise
        except Exception as error:
            raise DiscordWebhookError("Discord webhook request failed") from error


def _valid_base_url(base_url: str | None) -> str | None:
    if not base_url:
        return None

    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None

    return base_url


def _video_username(video: Video) -> str:
    if video.owner is None or not video.owner.username.strip():
        return "usuario"

    return video.owner.username.strip()
