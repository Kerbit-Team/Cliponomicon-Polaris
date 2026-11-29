"""``/share/{id}`` (decision 43): the card of a clip anyone may view and embed, and a generic one otherwise."""

import pytest

from app.modules.access.public import ANONYMOUS, AccessRule, Action, Effect, Scope
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.wiring import get_video_storage
from app.modules.notifications.public import DiscordSettings
from app.modules.videos.wiring import get_video_repository
from tests.fakes import FakeVideoStorage


@pytest.fixture
def storage(app, video_repository):
    storage = FakeVideoStorage()
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_video_storage] = lambda: storage
    return storage


def _clip(video_repository, video_factory, storage, tmp_path, **kwargs):
    clip = video_repository.add(video_factory(processing_status=VideoProcessingStatus.READY, **kwargs))
    video, thumbnail = tmp_path / f"{clip.id}.mp4", tmp_path / f"{clip.id}.jpg"
    video.write_bytes(b"mp4")
    thumbnail.write_bytes(b"jpg")
    storage.variant_paths[(clip.id, "original_h264")] = video
    storage.thumbnail_paths[clip.id] = thumbnail
    return clip


@pytest.mark.http
def test_a_public_clip_shows_its_card_and_sends_people_to_the_frontend(
    client, configure, storage, video_repository, video_factory, tmp_path
):
    configure(
        DiscordSettings,
        public_clip_base_url="https://api.example.com",
        frontend_clip_url="https://front.example.com/clips/{id}",
    )
    clip = _clip(video_repository, video_factory, storage, tmp_path, title='Boss "<b>"', thumbnail_path="t.jpg")

    page = client.get(f"/share/{clip.id}")

    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    html = page.text
    assert '<meta property="og:title" content="Boss &quot;&lt;b&gt;&quot;">' in html  # escaped, never raw HTML
    assert f'<meta property="og:video" content="https://api.example.com/share/{clip.id}/video.mp4">' in html
    assert f'<meta property="og:image" content="https://api.example.com/share/{clip.id}/thumbnail.jpg">' in html
    assert f'content="0;url=https://front.example.com/clips/{clip.id}"' in html
    assert client.get(f"/share/{clip.id}/video.mp4").content == b"mp4"
    assert client.get(f"/share/{clip.id}/thumbnail.jpg").headers["content-type"] == "image/jpeg"


@pytest.mark.http
@pytest.mark.parametrize("action", [Action.VIEW, Action.EMBED])
def test_a_clip_anonymous_visitors_may_not_embed_gets_a_generic_card_and_no_files(
    client, storage, access_rules, video_repository, video_factory, tmp_path, action
):
    clip = _clip(video_repository, video_factory, storage, tmp_path, title="Secret")
    access_rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, action, Scope.clip(clip.id)))

    html = client.get(f"/share/{clip.id}").text

    assert "Clip privado" in html and "Secret" not in html and "og:video" not in html
    assert "refresh" not in html  # no frontend page set
    assert client.get(f"/share/{clip.id}/video.mp4").status_code == 404
    assert client.get(f"/share/{clip.id}/thumbnail.jpg").status_code == 404


@pytest.mark.http
def test_a_missing_or_unready_clip_looks_like_a_private_one(client, storage, video_repository, video_factory):
    pending = video_repository.add(video_factory(processing_status=VideoProcessingStatus.PENDING, title="Soon"))
    from uuid import uuid4

    for clip_id in (pending.id, uuid4()):
        page = client.get(f"/share/{clip_id}")
        assert page.status_code == 200 and "Clip privado" in page.text and "Soon" not in page.text
        assert client.get(f"/share/{clip_id}/video.mp4").status_code == 404
