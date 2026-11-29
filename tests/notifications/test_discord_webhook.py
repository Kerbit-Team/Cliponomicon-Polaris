"""The Discord webhook channel (moved from media, B-102): no mentions, and no token in its errors."""

import json

import pytest

from app.modules.notifications.domain.ports import DiscordError
from app.modules.notifications.infrastructure.discord_webhook import DiscordWebhookChannel

URL = "https://discord.example/api/webhooks/1/secret-token"


class Response:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


@pytest.mark.unit
def test_it_posts_the_content_without_parsing_mentions(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.modules.notifications.infrastructure.discord_webhook.urlopen",
        lambda request, timeout: sent.append((request, timeout)) or Response(204),
    )

    DiscordWebhookChannel().post(URL, "@everyone ha subido un clip")

    [(request, timeout)] = sent
    assert (request.full_url, request.get_method(), timeout) == (URL, "POST", 10)
    assert json.loads(request.data) == {"content": "@everyone ha subido un clip", "allowed_mentions": {"parse": []}}


@pytest.mark.unit
def test_a_failure_says_what_went_wrong_without_the_webhook_url(monkeypatch):
    def broken(request, timeout):
        raise OSError(f"cannot reach {request.full_url}")

    monkeypatch.setattr("app.modules.notifications.infrastructure.discord_webhook.urlopen", broken)

    with pytest.raises(DiscordError) as error:
        DiscordWebhookChannel().post(URL, "x")
    assert str(error.value) == "Discord webhook request failed: OSError" and "secret-token" not in str(error.value)
