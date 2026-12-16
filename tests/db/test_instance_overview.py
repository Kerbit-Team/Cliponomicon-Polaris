from io import BytesIO
from uuid import UUID, uuid4

import pytest

from app.bootstrap.backoffice.status import gather_overview
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserNames, SqlAlchemyUserRepository
from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
from app.modules.videos.public import VideoProcessingStatus
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.application.storage_use import ReadStorageUse, StorageUse
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.modules.access.public import REGISTERED, Action, Effect, RuleSpec
from tests.db.builders import sql_check_access, sql_upload_video
from tests.fakes import FakeVideoStorage


def _upload(session, owner_id, title: str):
    # Restricted clips count as well: the overview is for admins (decision 27).
    return sql_upload_video(session).execute(
        UploadVideoCommand(owner_id=owner_id, title=title, description="", original_filename="clip.mp4",
                           content_type="video/mp4", file=BytesIO(b"video"),
                           access_rules=[RuleSpec(REGISTERED, Effect.BLOCK, Action.VIEW)]),
        Actor(id=owner_id, role=Role.USER),
    )


@pytest.mark.db
def test_overview_counts_accounts_and_clips_from_the_database(session, owner) -> None:
    owner_id = UUID(owner.id)
    broken = _upload(session, owner_id, "Roto")
    _upload(session, owner_id, "Esperando")
    SqlAlchemyClipProcessing(session).mark(broken.id, VideoProcessingStatus.FAILED)
    SqlAlchemyUnitOfWork(session).commit()
    admin = Actor(id=uuid4(), role=Role.ADMIN, name="boss")

    overview = gather_overview(
        admin, SqlAlchemyUserRepository(session), ListVideos(SqlAlchemyVideoRepository(session), sql_check_access(session)),
        SqlAlchemyUserNames(session), ReadStorageUse(SqlAlchemyVideoRepository(session), FakeVideoStorage()),
    )

    assert (overview.accounts.total_users, overview.accounts.active_users, overview.accounts.has_super_admin) == (1, 1, False)
    assert overview.clips == {
        VideoProcessingStatus.PENDING: 1,
        VideoProcessingStatus.PROCESSING: 0,
        VideoProcessingStatus.READY: 0,
        VideoProcessingStatus.FAILED: 1,
    }
    assert overview.storage == StorageUse(used_bytes=10, unmeasured_clips=0, free_bytes=50 * 1024**3)  # two of 5 bytes
    assert [video.title for video in overview.recent_failures] == ["Roto"]
    assert [name.username for name in overview.owners.values()] == ["owner"]
