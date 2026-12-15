from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.modules.accounts.application.register import (
    RegisterUser,
    RegisterUserCommand,
    UsernameAlreadyExistsError,
)
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.catalog.domain.catalog import VideoTagCreate
from app.modules.catalog.infrastructure.models import VideoTagModel
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoTagRepository
from app.modules.interactions.application.favorite_video import FavoriteVideo
from app.modules.interactions.infrastructure.models import VideoFavoriteModel
from app.modules.interactions.infrastructure.repository import SqlAlchemyInteractionRepository
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.infrastructure.repository import SqlAlchemyProcessingRecords
from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
from app.modules.videos.application.update_video import UpdateVideo, UpdateVideoCommand
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.domain.ports import VideoListFilters
from app.modules.videos.infrastructure.models import VideoModel
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.public import Clips
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_check_access, sql_upload_video
from tests.fakes import FakePasswordHasher, FakeVideoStorage, FakeVideoTranscoder


def _upload(session, owner_id, *, tag_ids=None, storage=None, access_rules=()):
    return sql_upload_video(session, storage).execute(
        UploadVideoCommand(
            owner_id=owner_id,
            title="Clip",
            description="Context",
            original_filename="clip.mp4",
            content_type="video/mp4",
            file=BytesIO(b"video"),
            tag_ids=tag_ids or [],
            access_rules=list(access_rules),
        ),
        Actor(id=owner_id, role=Role.USER),
    )


@pytest.mark.db
def test_repository_changes_are_not_saved_without_commit(session, read) -> None:
    tag = SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="speedrun"))

    assert tag.name == "speedrun"
    assert read(select(VideoTagModel)) == []

    session.rollback()
    assert read(select(VideoTagModel)) == []


@pytest.mark.db
def test_unit_of_work_commit_saves_repository_changes(session, read) -> None:
    SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="speedrun"))

    SqlAlchemyUnitOfWork(session).commit()

    assert [tag.name for tag in read(select(VideoTagModel))] == ["speedrun"]


@pytest.mark.db
def test_failed_upload_saves_nothing_and_removes_the_file(session, read, owner) -> None:
    storage = FakeVideoStorage()

    with pytest.raises(IntegrityError):
        # The clip row is written first; the unknown tag fails afterwards.
        _upload(session, UUID(owner.id), tag_ids=[uuid4()], storage=storage)

    assert read(select(VideoModel)) == []
    assert len(storage.saved) == 1
    assert storage.deleted == [storage.saved[0]["video_id"]]


@pytest.mark.db
def test_failed_update_keeps_previous_values(session, session_factory, read, owner) -> None:
    video = _upload(session, UUID(owner.id))

    with session_factory() as request_session:
        update = UpdateVideo(
            SqlAlchemyVideoRepository(request_session),
            SqlAlchemyUnitOfWork(request_session),
        )
        with pytest.raises(IntegrityError):
            update.execute(
                UpdateVideoCommand(video_id=video.id, title="Changed", tag_ids=[uuid4()]),
                Actor(id=UUID(owner.id), role=Role.USER),
            )

    assert [model.title for model in read(select(VideoModel))] == ["Clip"]


@pytest.mark.db
def test_duplicate_username_saves_nothing(session, read) -> None:
    register = RegisterUser(
        SqlAlchemyUserRepository(session),
        FakePasswordHasher(),
        SqlAlchemyUnitOfWork(session),
    )
    register.execute(RegisterUserCommand(username="alice", password="secret123"))

    with pytest.raises(UsernameAlreadyExistsError):
        register.execute(RegisterUserCommand(username="alice", password="other123"))

    assert [user.username for user in read(select(UserModel))] == ["alice"]


@pytest.mark.db
def test_upload_returns_owner_and_relations_from_the_database(session, owner) -> None:
    tag = SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="boss"))
    SqlAlchemyUnitOfWork(session).commit()

    video = _upload(session, UUID(owner.id), tag_ids=[tag.id])
    result = SqlAlchemyVideoRepository(session).list_visible(
        filters=VideoListFilters(),
        limit=20,
        offset=0,
    )

    assert video.owner is not None and video.owner.username == "owner"
    assert [video_tag.name for video_tag in video.tags] == ["boss"]
    assert [item.id for item in result.items] == [video.id]


@pytest.mark.db
def test_favorite_saves_favorite_and_counter_together(session, read, owner) -> None:
    video = _upload(session, UUID(owner.id))
    actor = Actor(id=UUID(owner.id), role=Role.USER)

    FavoriteVideo(
        Clips(SqlAlchemyVideoRepository(session)),
        SqlAlchemyInteractionRepository(session),
        SqlAlchemyUnitOfWork(session),
        sql_check_access(session),
    ).add(video.id, actor)

    assert len(read(select(VideoFavoriteModel))) == 1
    assert [model.favorite_count for model in read(select(VideoModel))] == [1]


@pytest.mark.db
def test_processing_saves_each_state(session, session_factory, read, owner) -> None:
    video = _upload(session, UUID(owner.id))
    seen_during_transcode = []

    class ObservingTranscoder(FakeVideoTranscoder):
        def transcode(self, video_id):
            seen_during_transcode.extend(
                model.processing_status for model in read(select(VideoModel))
            )
            return super().transcode(video_id)

    with session_factory() as worker_session:
        processed = ProcessVideo(
            SqlAlchemyClipProcessing(worker_session),
            SqlAlchemyProcessingRecords(worker_session),
            ObservingTranscoder(),
            SqlAlchemyUnitOfWork(worker_session),
        ).execute(video.id)

    assert seen_during_transcode == ["processing"]
    assert processed.value == "ready"
    assert [model.processing_status for model in read(select(VideoModel))] == ["ready"]
