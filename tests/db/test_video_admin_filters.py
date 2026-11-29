from io import BytesIO
from uuid import UUID

import pytest

from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.domain.ports import VideoListFilters
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video


def _upload(session, owner_id, title: str):
    return sql_upload_video(session).execute(
        UploadVideoCommand(
            owner_id=owner_id,
            title=title,
            description="",
            original_filename="clip.mp4",
            content_type="video/mp4",
            file=BytesIO(b"video"),
        ),
        Actor(id=owner_id, role=Role.USER),
    )


@pytest.mark.db
def test_list_filters_by_processing_status(session, owner) -> None:
    owner_id = UUID(owner.id)
    failed = _upload(session, owner_id, "Roto")
    _upload(session, owner_id, "Pendiente")
    SqlAlchemyMediaProcessingRepository(session).mark_failed(failed.id, error_type="transcode", error_message="boom", job_id=None, duration_ms=None)
    SqlAlchemyUnitOfWork(session).commit()
    repository = SqlAlchemyVideoRepository(session)

    def titles(**filters) -> list[str]:
        result = repository.list_visible(filters=VideoListFilters(**filters), limit=10, offset=0)
        return sorted(video.title for video in result.items)

    assert titles(processing_status="failed") == ["Roto"]
    assert titles(processing_status="pending") == ["Pendiente"]
