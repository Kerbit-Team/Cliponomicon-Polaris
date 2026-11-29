"""``DiscordChannel`` over a Discord webhook (moved from media, B-102)."""

import json
from urllib.request import Request, urlopen

from app.modules.notifications.domain.ports import DiscordChannel, DiscordError


class DiscordWebhookChannel(DiscordChannel):
    def __init__(self, timeout_seconds: int = 10) -> None:
        self.timeout_seconds = timeout_seconds

    def post(self, webhook_url: str, content: str) -> None:
        # No mentions are parsed: a username like «@everyone» stays plain text.
        payload = {"content": content, "allowed_mentions": {"parse": []}}
        request = Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "Cliponomicon-Polaris/discord-webhook"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                if response.status >= 400:
                    raise DiscordError(f"Discord webhook returned HTTP {response.status}")
        except DiscordError:
            raise
        except Exception as error:
            # The URL carries the webhook's secret token: it never goes into the message.
            raise DiscordError(f"Discord webhook request failed: {type(error).__name__}") from error
