"""The card of a clip shared outside: whose name it carries (B-104)."""

from uuid import uuid4

import pytest

from app.modules.notifications.wiring import _VideosShareableClips
from app.modules.videos.public import VideoProcessingStatus
from tests.factories import make_user, make_video
from tests.fakes import FakeUserNames, FakeVideoRepository, FakeVideoStorage, open_access


@pytest.mark.unit
@pytest.mark.parametrize(("display_name", "shown"), [("Ana", "Ana"), (None, "ana_92")])
def test_the_card_carries_the_visible_name_of_the_owner_or_else_the_username(display_name, shown) -> None:
    owner, videos = make_user(username="ana_92", display_name=display_name), FakeVideoRepository()
    clip = videos.add(make_video(owner_id=owner.id, processing_status=VideoProcessingStatus.READY))
    clips = _VideosShareableClips(videos, open_access(), FakeVideoStorage(), FakeUserNames(videos))
    assert clips.card(clip.id).owner_name == "usuario"  # an account that is gone

    videos.add_owner(owner)

    assert clips.card(clip.id).owner_name == shown
    assert clips.card(uuid4()) is None
