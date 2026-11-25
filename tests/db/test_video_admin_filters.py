from io import BytesIO
from uuid import UUID

import pytest

from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.videos.application.upload_video import UploadVideo, UploadVideoCommand
from app.modules.videos.domain.ports import VideoListFilters
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.fakes import FakeVideoStorage


def _upload(session, owner_id, title: str, registered_only: bool = False):
    return UploadVideo(SqlAlchemyVideoRepository(session), FakeVideoStorage(), SqlAlchemyUnitOfWork(session)).execute(
        UploadVideoCommand(
            owner_id=owner_id,
            title=title,
            description="",
            original_filename="clip.mp4",
            content_type="video/mp4",
            file=BytesIO(b"video"),
            is_registered_only=registered_only,
        )
    )


@pytest.mark.db
def test_list_filters_by_processing_status_and_visibility(session, owner) -> None:
    owner_id = UUID(owner.id)
    failed = _upload(session, owner_id, "Roto")
    _upload(session, owner_id, "Pendiente", registered_only=True)
    SqlAlchemyMediaProcessingRepository(session).mark_failed(failed.id, error_type="transcode", error_message="boom", job_id=None, duration_ms=None)
    SqlAlchemyUnitOfWork(session).commit()
    repository = SqlAlchemyVideoRepository(session)

    def titles(**filters) -> list[str]:
        result = repository.list_visible(
            current_user_id=owner_id, filters=VideoListFilters(**filters), limit=10, offset=0
        )
        return sorted(video.title for video in result.items)

    assert titles(processing_status="failed") == ["Roto"]
    assert titles(processing_status="pending") == ["Pendiente"]
    assert titles(registered_only=True) == ["Pendiente"]
    assert titles(registered_only=False) == ["Roto"]
