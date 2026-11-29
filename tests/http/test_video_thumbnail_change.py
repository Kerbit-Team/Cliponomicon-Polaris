"""Changing the thumbnail over HTTP (B-074, decision 36): 202, the errors and what the detail shows."""

import pytest

from app.modules.accounts.wiring import get_current_user, get_optional_current_user
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.modules.media.wiring import get_video_storage
from app.modules.videos.wiring import get_video_repository
from app.shared.domain.actor import Role

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"


@pytest.fixture
def clip(app, tmp_path, video_factory, video_repository, user_factory, outbox):
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_video_storage] = lambda: LocalVideoStorage(root_path=str(tmp_path))
    owner = user_factory()
    video = video_repository.add(
        video_factory(
            owner_id=owner.id, processing_status=VideoProcessingStatus.READY, duration_seconds=20.0,
            thumbnail_path="thumbnails/x/thumbnail.jpg",
        )
    )
    _as(app, owner)
    return video


def _as(app, user) -> None:
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = lambda: user


def _events(outbox) -> list:
    return [message for message in outbox.messages if getattr(message, "event_type", "") == "media.thumbnail.requested"]


@pytest.mark.http
def test_an_instant_an_image_and_the_default_are_accepted_for_the_worker(app, client, clip, outbox, tmp_path):
    instant = client.put(f"/videos/{clip.id}/thumbnail", json={"at_seconds": 12.5})
    assert instant.status_code == 202 and instant.json()["thumbnail_status"] == "pending"
    detail = client.get(f"/videos/{clip.id}").json()
    assert (detail["thumbnail_status"], detail["thumbnail_error"]) == ("pending", None)
    assert detail["thumbnail_url"] == f"/videos/{clip.id}/thumbnail?v=0"  # the previous one, until the new is ready

    image = client.put(f"/videos/{clip.id}/thumbnail", files={"image": ("me.png", PNG, "image/png")})
    assert image.status_code == 202
    assert client.delete(f"/videos/{clip.id}/thumbnail").status_code == 202

    instant_event, image_event, default_event = _events(outbox)
    assert (instant_event.at_seconds, image_event.upload is not None, default_event.at_seconds) == (12.5, True, 0.0)
    assert (tmp_path / image_event.upload).read_bytes() == PNG
    assert client.get(f"/videos/{clip.id}").json()["thumbnail_status"] == "pending"


@pytest.mark.http
def test_only_the_owner_and_admins_may_change_it(app, client, clip, user_factory, audit_log):
    _as(app, user_factory())
    assert client.put(f"/videos/{clip.id}/thumbnail", json={"at_seconds": 1}).status_code == 403
    _as(app, None)
    assert client.put(f"/videos/{clip.id}/thumbnail", json={"at_seconds": 1}).status_code == 401
    _as(app, user_factory(role=Role.ADMIN))
    assert client.delete(f"/videos/{clip.id}/thumbnail").status_code == 202
    assert [entry.action for entry in audit_log.entries] == ["media.thumbnail.change"]


@pytest.mark.http
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"json": {"at_seconds": 20.5}}, 422),
        ({"json": {"at_seconds": -1}}, 422),
        ({"json": {"at": 1}}, 422),
        ({"files": {"other": ("a.png", PNG, "image/png")}}, 422),
        ({"files": {"image": ("a.png", b"<svg/>", "image/png")}}, 415),
        ({"files": {"image": ("a.gif", b"GIF89a....", "image/gif")}}, 415),
        ({"content": b"at_seconds=1", "headers": {"content-type": "text/plain"}}, 415),
    ],
)
def test_bad_requests(client, clip, outbox, kwargs, expected):
    assert client.put(f"/videos/{clip.id}/thumbnail", **kwargs).status_code == expected
    assert _events(outbox) == []


@pytest.mark.http
def test_an_image_over_the_maximum_is_413_and_not_kept(client, clip, configure, tmp_path):
    from app.modules.media.public import ThumbnailSettings

    configure(ThumbnailSettings, max_image_mb=1)

    response = client.put(f"/videos/{clip.id}/thumbnail", files={"image": ("big.png", PNG + b"x" * (1024 * 1024), "image/png")})

    assert response.status_code == 413
    uploads = tmp_path / "thumbnail_uploads" / str(clip.id)
    assert not uploads.exists() or not any(uploads.iterdir())


@pytest.mark.http
def test_a_clip_that_is_not_ready_or_does_not_exist(client, clip, video_factory, video_repository):
    pending = video_repository.add(video_factory(owner_id=clip.owner_id))
    assert client.put(f"/videos/{pending.id}/thumbnail", json={"at_seconds": 0}).status_code == 409
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.delete(f"/videos/{missing}/thumbnail").status_code == 404
