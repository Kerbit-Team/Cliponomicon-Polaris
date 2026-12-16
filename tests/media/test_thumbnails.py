"""Changing a clip's thumbnail (B-074, decision 36): the request, the worker's step and the flow."""

import io
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.media.application.errors import ImageTooLargeError, UnsupportedImageError
from app.modules.media.application.thumbnails import (
    TEMPORARY_FAILURE,
    ChangeThumbnailHandler,
    RequestThumbnail,
    ThumbnailClipNotFoundError,
    ThumbnailClipNotReadyError,
    ThumbnailInstantError,
    ThumbnailPermissionError,
    ThumbnailServices,
)
from app.modules.media.domain.events import ThumbnailChangeRequested, ThumbnailFailed, ThumbnailUpdated
from app.modules.media.domain.jobs import ExtractThumbnail, NormalizeThumbnail
from app.modules.media.domain.media import OriginalMissingError
from app.modules.videos.public import VideoProcessingStatus
from app.modules.media.domain.thumbnails import ThumbnailError, frame_instant, image_type
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.shared.domain.actor import Actor, Role
from app.shared.domain.jobs import PermanentJobError
from tests.factories import make_video
from tests.fakes import (
    FakeAuditLog,
    FakeClipProcessing,
    FakeOutbox,
    FakeUnitOfWork,
    FakeVideoRepository,
    FakeVideoTranscoder,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"rest of the image"
owner = Actor(id=uuid4(), role=Role.USER, name="owner")
other = Actor(id=uuid4(), role=Role.USER, name="other")
admin = Actor(id=uuid4(), role=Role.ADMIN, name="admin")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("at", "duration", "expected"),
    [(0, 30.0, 0.0), (12.5, 30.0, 12.5), (1.0, 1.0, 0.9), (5.0, 0.5, 0.4), (3.0, None, 3.0), (0, 0.05, 0.0)],
)
def test_an_instant_is_kept_inside_the_clip(at, duration, expected) -> None:
    # B-128: a clip of 1 s or less has no frame at second 1, nor at its very end.
    assert frame_instant(at, duration) == pytest.approx(expected)


@pytest.mark.unit
def test_an_image_type_comes_from_its_first_bytes() -> None:
    assert image_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert image_type(PNG) == "image/png"
    assert image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert image_type(b"<?php echo 1;") is None and image_type(b"GIF89a") is None


@pytest.fixture
def world(tmp_path):
    videos = FakeVideoRepository()
    clip = videos.add(make_video(owner_id=owner.id, processing_status=VideoProcessingStatus.READY, duration_seconds=30.0))
    clips, storage = FakeClipProcessing(videos), LocalVideoStorage(root_path=str(tmp_path))
    outbox, uow, audit, transcoder = FakeOutbox(), FakeUnitOfWork(), FakeAuditLog(), FakeVideoTranscoder()
    request = RequestThumbnail(clips, storage, outbox, uow, audit, lambda: 0.0, lambda: 100)

    @contextmanager
    def services():
        yield ThumbnailServices(clips, storage, transcoder, outbox, uow)

    return SimpleNamespace(
        clip=clip, videos=videos, storage=storage, outbox=outbox, uow=uow, audit=audit, transcoder=transcoder,
        request=request, handler=ChangeThumbnailHandler(services), root=tmp_path,
    )


@pytest.mark.unit
def test_asking_for_an_instant_leaves_the_clip_pending_with_its_event(world) -> None:
    asked = world.request.at_instant(world.clip.id, owner, 12.5)

    stored = world.videos.videos[world.clip.id]
    assert (stored.thumbnail_status, stored.thumbnail_request_id, world.uow.commits) == ("pending", asked.request_id, 1)
    (event,) = world.outbox.messages
    assert isinstance(event, ThumbnailChangeRequested) and (event.at_seconds, event.upload) == (12.5, None)
    assert world.audit.entries == []  # the owner on its own clip


@pytest.mark.unit
def test_who_and_when_may_ask(world) -> None:
    with pytest.raises(ThumbnailPermissionError):
        world.request.at_instant(world.clip.id, other, 1)
    with pytest.raises(ThumbnailClipNotFoundError):
        world.request.at_instant(uuid4(), owner, 1)
    with pytest.raises(ThumbnailInstantError):
        world.request.at_instant(world.clip.id, owner, 30.5)
    pending = world.videos.add(make_video(owner_id=owner.id))
    with pytest.raises(ThumbnailClipNotReadyError):
        world.request.reset(pending.id, owner)

    world.request.reset(world.clip.id, admin)
    (entry,) = world.audit.entries
    assert (entry.action, entry.metadata) == ("media.thumbnail.change", {"source": "default", "at_seconds": 0.0})


@pytest.mark.unit
def test_an_upload_is_kept_apart_and_checked_by_its_bytes(world) -> None:
    asked = world.request.from_image(world.clip.id, owner, io.BytesIO(PNG))

    (event,) = world.outbox.messages
    assert event.upload == f"thumbnail_uploads/{world.clip.id}/{asked.request_id}"
    assert (world.root / event.upload).read_bytes() == PNG
    with pytest.raises(UnsupportedImageError):
        world.request.from_image(world.clip.id, owner, io.BytesIO(b"<svg onload=alert(1)>"))
    with pytest.raises(ImageTooLargeError):
        world.request.from_image(world.clip.id, owner, io.BytesIO(PNG + b"x" * 200))
    assert len(list((world.root / "thumbnail_uploads" / str(world.clip.id)).iterdir())) == 1  # nothing else kept


def _order(world, **changes):
    request_id = world.videos.videos[world.clip.id].thumbnail_request_id
    return ExtractThumbnail(clip_id=world.clip.id, request_id=request_id, at_seconds=12.5, **changes)


@pytest.mark.unit
def test_the_worker_puts_the_new_thumbnail_in_place_and_says_so(world) -> None:
    world.request.at_instant(world.clip.id, owner, 12.5)
    world.outbox.messages.clear()

    world.handler.execute(_order(world))

    stored = world.videos.videos[world.clip.id]
    assert (stored.thumbnail_status, stored.thumbnail_version, stored.thumbnail_path) == (
        "ready", 1, f"thumbnails/{world.clip.id}/thumbnail.jpg"
    )
    assert (world.root / stored.thumbnail_path).read_bytes() == b"frame"
    assert stored.storage_bytes == len(b"frame")  # measured with the new file in place (B-077)
    assert world.transcoder.extracted == [(world.clip.id, 12.5)]
    (event,) = world.outbox.messages
    assert isinstance(event, ThumbnailUpdated) and event.version == 1
    assert not (world.root / "thumbnail_tmp" / str(world.clip.id)).exists() or not any(
        (world.root / "thumbnail_tmp" / str(world.clip.id)).iterdir()
    )


@pytest.mark.unit
def test_an_uploaded_image_is_normalized_and_its_upload_removed(world) -> None:
    asked = world.request.from_image(world.clip.id, owner, io.BytesIO(PNG))
    upload = world.outbox.messages[0].upload

    world.handler.execute(NormalizeThumbnail(clip_id=world.clip.id, request_id=asked.request_id, upload=upload))

    assert world.transcoder.normalized == [PNG]
    assert not (world.root / upload).exists()
    assert (world.root / f"thumbnails/{world.clip.id}/thumbnail.jpg").read_bytes() == b"normalized"


@pytest.mark.unit
def test_the_last_request_wins(world) -> None:
    world.request.at_instant(world.clip.id, owner, 1)
    older = _order(world)
    world.request.at_instant(world.clip.id, owner, 2)

    world.handler.execute(older)  # late: a newer request replaced it

    stored = world.videos.videos[world.clip.id]
    assert (stored.thumbnail_status, stored.thumbnail_version, world.transcoder.extracted) == ("pending", 0, [])
    latest = _order(world)
    world.handler.execute(latest)
    assert world.videos.videos[world.clip.id].thumbnail_version == 1
    world.handler.execute(latest)  # the same order again: the request is closed, nothing happens
    assert world.videos.videos[world.clip.id].thumbnail_version == 1 and len(world.transcoder.extracted) == 1


@pytest.mark.unit
@pytest.mark.parametrize("error", [ThumbnailError("La imagen no se puede leer."), OriginalMissingError("gone")])
def test_a_permanent_failure_marks_it_failed_and_keeps_the_old_one(world, error) -> None:
    world.request.at_instant(world.clip.id, owner, 1)
    world.transcoder.error = error

    with pytest.raises(PermanentJobError):
        world.handler.execute(_order(world, last_attempt=False))

    stored = world.videos.videos[world.clip.id]
    assert stored.thumbnail_status == "failed" and stored.thumbnail_path == world.clip.thumbnail_path
    assert stored.thumbnail_error in {"La imagen no se puede leer.", "El vídeo original no se puede leer."}
    assert isinstance(world.outbox.messages[-1], ThumbnailFailed)


@pytest.mark.unit
def test_a_temporary_failure_is_retried_and_fails_only_on_the_last_attempt(world) -> None:
    world.request.at_instant(world.clip.id, owner, 1)
    world.transcoder.error = TimeoutError("ffmpeg took too long")

    first = _order(world, last_attempt=False)
    with pytest.raises(TimeoutError):
        world.handler.execute(first)
    assert world.videos.videos[world.clip.id].thumbnail_status == "pending"
    with pytest.raises(TimeoutError):
        world.handler.execute(first.model_copy(update={"last_attempt": True}))
    assert world.videos.videos[world.clip.id].thumbnail_error == TEMPORARY_FAILURE


@pytest.mark.unit
def test_the_flow_sends_the_order_its_request_needs() -> None:
    from app.modules.orchestration.flows.thumbnail_change import THUMBNAIL_CHANGE

    clip, request = str(uuid4()), str(uuid4())
    attempt = SimpleNamespace(number=1, last=False)
    instant = THUMBNAIL_CHANGE.context({"clip_id": clip, "request_id": request, "at_seconds": 3.5, "upload": None})
    image = THUMBNAIL_CHANGE.context({"clip_id": clip, "request_id": request, "upload": "thumbnail_uploads/x/y"})

    extract = THUMBNAIL_CHANGE.steps[0].order(instant, attempt)
    normalize = THUMBNAIL_CHANGE.steps[0].order(image, attempt)
    assert isinstance(extract, ExtractThumbnail) and extract.at_seconds == 3.5 and extract.last_attempt is False
    assert isinstance(normalize, NormalizeThumbnail) and normalize.upload == "thumbnail_uploads/x/y"
    assert THUMBNAIL_CHANGE.one_running_per_context is False
