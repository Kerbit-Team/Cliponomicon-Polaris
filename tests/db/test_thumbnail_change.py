"""The thumbnail columns in SQL (B-074): only the last request is closed, and the version goes up."""

from io import BytesIO
from uuid import UUID, uuid4

import pytest

from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video


@pytest.mark.db
def test_only_the_last_request_finishes_or_fails(session, owner) -> None:
    owner_id = UUID(owner.id)
    clip = sql_upload_video(session).execute(
        UploadVideoCommand(
            owner_id=owner_id, title="clip", description="", original_filename="clip.mp4",
            content_type="video/mp4", file=BytesIO(b"video"),
        ),
        Actor(id=owner_id, role=Role.USER),
    )
    media, videos = SqlAlchemyMediaProcessingRepository(session), SqlAlchemyVideoRepository(session)
    assert (videos.get_by_id(clip.id).thumbnail_status, videos.get_by_id(clip.id).thumbnail_version) == ("ready", 0)
    older, newer = uuid4(), uuid4()

    media.request_thumbnail(clip.id, older)
    media.request_thumbnail(clip.id, newer)
    SqlAlchemyUnitOfWork(session).commit()
    assert media.finish_thumbnail(clip.id, older, "thumbnails/x.jpg") is None
    assert media.fail_thumbnail(clip.id, older, "no") is False
    assert videos.get_by_id(clip.id).thumbnail_request_id == newer

    assert media.finish_thumbnail(clip.id, newer, "thumbnails/new.jpg") == 1
    SqlAlchemyUnitOfWork(session).commit()
    done = videos.get_by_id(clip.id)
    assert (done.thumbnail_status, done.thumbnail_version, done.thumbnail_path, done.thumbnail_request_id) == (
        "ready", 1, "thumbnails/new.jpg", None
    )
    assert media.finish_thumbnail(clip.id, newer, "thumbnails/new.jpg") is None  # closed: a repeat does nothing

    third = uuid4()
    media.request_thumbnail(clip.id, third)
    assert media.fail_thumbnail(clip.id, third, "x" * 300) is True
    failed = videos.get_by_id(clip.id)
    assert (failed.thumbnail_status, len(failed.thumbnail_error), failed.thumbnail_version) == ("failed", 255, 1)
