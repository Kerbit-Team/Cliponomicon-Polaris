"""Discord notices (B-079, B-046): at most one per clip and per carousel day, each with its outcome."""

from dataclasses import replace
from datetime import date, datetime, timezone
from uuid import UUID, uuid4

import pytest

from app.modules.notifications.application.notices import DiscordConfig, Notices
from app.modules.notifications.domain.deliveries import DeliveryKind, DeliveryStatus
from app.modules.notifications.domain.ports import DiscordError, ShareableClips
from app.modules.notifications.domain.share import ShareCard
from tests.fakes import FakeDeliveryRepository, FakeDiscordChannel, FakeUnitOfWork

ON = DiscordConfig(True, "https://discord.example/clips", "https://discord.example/carousel", "https://api.example.com/")
NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)


class Clips(ShareableClips):
    def __init__(self, *shown: UUID) -> None:
        self.shown = set(shown)

    def card(self, clip_id):
        return ShareCard(clip_id, "Boss", "@everyone", 1280, 720, True) if clip_id in self.shown else None

    def video_file(self, clip_id):
        return None

    def thumbnail_file(self, clip_id):
        return None


def _notices(clips, channel=None, config=ON):
    deliveries, unit_of_work = FakeDeliveryRepository(), FakeUnitOfWork()
    notices = Notices(deliveries, clips, channel or FakeDiscordChannel(), unit_of_work, lambda: config, lambda: NOW)
    return notices, deliveries, unit_of_work


@pytest.mark.unit
def test_a_ready_public_clip_is_announced_once_with_its_share_link():
    clip, channel = uuid4(), FakeDiscordChannel()
    notices, deliveries, unit_of_work = _notices(Clips(clip), channel)

    assert notices.clip_ready(clip) == DeliveryStatus.SENT
    assert notices.clip_ready(clip) is None  # processed again: not announced twice

    assert channel.posts == [("https://discord.example/clips", f"@everyone ha subido un clip\nhttps://api.example.com/share/{clip}")]
    delivery = deliveries.find(DeliveryKind.CLIP_READY, str(clip))
    assert (delivery.status, delivery.reason, delivery.created_at) == (DeliveryStatus.SENT, None, NOW)
    assert unit_of_work.commits == 1


@pytest.mark.unit
@pytest.mark.parametrize(
    ("config", "public", "reason"),
    [
        (replace(ON, enabled=False), True, "disabled"),
        (replace(ON, clip_webhook_url=None), True, "missing_webhook_url"),
        (replace(ON, public_base_url=None), True, "missing_public_base_url"),
        (ON, False, "not_public"),
    ],
)
def test_a_clip_that_cannot_be_announced_is_skipped_for_good_with_its_reason(config, public, reason):
    clip, channel = uuid4(), FakeDiscordChannel()
    notices, deliveries, _ = _notices(Clips(clip) if public else Clips(), channel, config)

    assert notices.clip_ready(clip) == DeliveryStatus.SKIPPED
    assert channel.posts == []
    assert deliveries.find(DeliveryKind.CLIP_READY, str(clip)).reason == reason


@pytest.mark.unit
def test_a_failing_webhook_is_retried_and_recorded_only_on_the_last_attempt():
    clip, channel = uuid4(), FakeDiscordChannel(error=DiscordError("Discord webhook returned HTTP 500"))
    notices, deliveries, _ = _notices(Clips(clip), channel)

    with pytest.raises(DiscordError):
        notices.clip_ready(clip, last_attempt=False)
    assert deliveries.find(DeliveryKind.CLIP_READY, str(clip)) is None  # the retry still sends it

    with pytest.raises(DiscordError):
        notices.clip_ready(clip, last_attempt=True)
    delivery = deliveries.find(DeliveryKind.CLIP_READY, str(clip))
    assert (delivery.status, delivery.reason) == (DeliveryStatus.FAILED, "Discord webhook returned HTTP 500")


@pytest.mark.unit
def test_the_carousel_goes_once_a_day_to_its_own_webhook_without_clips_hidden_since():
    shown, hidden, channel = uuid4(), uuid4(), FakeDiscordChannel()
    notices, deliveries, _ = _notices(Clips(shown), channel)
    day = date(2026, 11, 29)

    assert notices.carousel(day, [hidden, shown]) == DeliveryStatus.SENT
    assert notices.carousel(day, [hidden, shown]) is None

    assert channel.posts == [
        ("https://discord.example/carousel", f"Carrusel del 29/11/2026\nhttps://api.example.com/share/{shown}")
    ]
    assert deliveries.find(DeliveryKind.CAROUSEL, "2026-11-29").status == DeliveryStatus.SENT


@pytest.mark.unit
@pytest.mark.parametrize(
    ("config", "reason"), [(ON, "empty"), (replace(ON, carousel_webhook_url=None), "missing_webhook_url")]
)
def test_an_empty_carousel_or_one_without_webhook_is_skipped(config, reason):
    channel = FakeDiscordChannel()
    notices, deliveries, _ = _notices(Clips(), channel, config)

    assert notices.carousel(date(2026, 11, 29), [uuid4()]) == DeliveryStatus.SKIPPED
    assert channel.posts == [] and deliveries.find(DeliveryKind.CAROUSEL, "2026-11-29").reason == reason
