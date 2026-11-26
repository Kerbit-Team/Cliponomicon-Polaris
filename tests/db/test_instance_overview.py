from io import BytesIO
from uuid import UUID, uuid4

import pytest

from app.bootstrap.backoffice.status import gather_overview
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.media.public import QueueSummary, VideoProcessingStatus
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.application.upload_video import UploadVideo, UploadVideoCommand
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.fakes import FakeVideoStorage


def _upload(session, owner_id, title: str):
    return UploadVideo(SqlAlchemyVideoRepository(session), FakeVideoStorage(), SqlAlchemyUnitOfWork(session)).execute(
        UploadVideoCommand(owner_id=owner_id, title=title, description="", original_filename="clip.mp4",
                           content_type="video/mp4", file=BytesIO(b"video"), is_registered_only=True)
    )


@pytest.mark.db
def test_overview_counts_accounts_and_clips_from_the_database(session, owner) -> None:
    owner_id = UUID(owner.id)
    broken = _upload(session, owner_id, "Roto")
    _upload(session, owner_id, "Esperando")
    SqlAlchemyMediaProcessingRepository(session).mark_failed(
        broken.id, error_type="transcode", error_message="boom", job_id=None, duration_ms=None
    )
    SqlAlchemyUnitOfWork(session).commit()
    admin = Actor(id=uuid4(), role=Role.ADMIN, name="boss")
    queue = QueueSummary(reachable=True, detail="Healthy", queued=2, workers=1)

    overview = gather_overview(admin, SqlAlchemyUserRepository(session), ListVideos(SqlAlchemyVideoRepository(session)), lambda: queue)

    assert (overview.accounts.total_users, overview.accounts.active_users, overview.accounts.has_super_admin) == (1, 1, False)
    assert overview.clips == {
        VideoProcessingStatus.PENDING: 1,
        VideoProcessingStatus.PROCESSING: 0,
        VideoProcessingStatus.READY: 0,
        VideoProcessingStatus.FAILED: 1,
    }
    assert [video.title for video in overview.recent_failures] == ["Roto"]
    assert overview.queue is queue
