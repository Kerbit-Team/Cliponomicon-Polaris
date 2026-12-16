"""Processing a clip in SQL: its status in ``videos``, its variants and errors in ``media``, always together (B-101)."""

from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select

from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.application.retry_processing import RetryVideoProcessing
from app.modules.media.infrastructure.models import VideoProcessingErrorModel, VideoVariantModel
from app.modules.media.infrastructure.repository import SqlAlchemyFilesOfClips, SqlAlchemyProcessingRecords
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
from app.modules.videos.infrastructure.models import VideoModel
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.public import ProcessedClip, VideoProcessingStatus
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video
from tests.fakes import FakeAuditLog, FakeOutbox, FakeVideoStorage, FakeVideoTranscoder


def _clip(session, owner) -> UUID:
    command = UploadVideoCommand(
        owner_id=UUID(owner.id), title="clip", description="", original_filename="clip.mp4", content_type="video/mp4",
        file=BytesIO(b"video"),
    )
    return sql_upload_video(session).execute(command, Actor(id=UUID(owner.id), role=Role.USER)).id


def _process(session, clip, error=None, storage=None, **options):
    return ProcessVideo(
        SqlAlchemyClipProcessing(session), SqlAlchemyProcessingRecords(session), FakeVideoTranscoder(error=error),
        storage or FakeVideoStorage(), SqlAlchemyUnitOfWork(session),
    ).execute(clip, **options)


@pytest.mark.db
def test_each_change_of_status_saves_both_sides(session, session_factory, owner) -> None:
    clip = _clip(session, owner)

    def saved():
        with session_factory() as other:
            video = SqlAlchemyVideoRepository(other).get_by_id(clip)
            files = SqlAlchemyFilesOfClips(other).read([clip]).get(clip)
            return video, [v.variant_type.value for v in files.variants], files.latest_error

    assert _process(session, clip, RuntimeError("first"), last_attempt=False) == VideoProcessingStatus.PENDING
    video, variants, error = saved()
    assert (video.processing_status, variants, error.attempt) == (VideoProcessingStatus.PENDING, [], 1)

    assert _process(session, clip, RuntimeError("second")) == VideoProcessingStatus.FAILED
    video, variants, error = saved()
    assert (video.processing_status, error.attempt, error.error_message) == (VideoProcessingStatus.FAILED, 2, "second")

    storage = FakeVideoStorage()
    RetryVideoProcessing(
        SqlAlchemyClipProcessing(session), SqlAlchemyProcessingRecords(session), storage, FakeOutbox(),
        SqlAlchemyUnitOfWork(session), FakeAuditLog(),
    ).execute(clip, Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root"))
    assert saved()[0].processing_status == VideoProcessingStatus.PENDING

    assert _process(session, clip) == VideoProcessingStatus.READY
    video, variants, error = saved()
    assert (video.processing_status, video.width, video.duration_seconds) == (VideoProcessingStatus.READY, 1920, 12.5)
    assert (video.aspect_ratio.value, variants, error.attempt) == ("16:9", ["low_h264"], 2)

    clips = SqlAlchemyClipProcessing(session)
    assert (clips.state(clip).owner_id, clips.state(clip).duration_seconds) == (UUID(owner.id), 12.5)
    clips.reset(clip)
    SqlAlchemyProcessingRecords(session).replace_variants(clip, [])
    SqlAlchemyUnitOfWork(session).commit()
    video, variants, _ = saved()
    assert (video.width, video.duration_seconds, video.thumbnail_path, variants) == (None, None, None, [])


@pytest.mark.db
def test_the_size_follows_the_files_when_they_are_made_and_thrown_away(session, read, owner) -> None:
    clip, storage = _clip(session, owner), FakeVideoStorage()
    size = select(VideoModel.storage_bytes)
    assert read(size) == [5]  # the original, from the upload

    storage.sizes[clip] = 80
    _process(session, clip, storage=storage)
    assert read(size) == [80]

    SqlAlchemyClipProcessing(session).mark(clip, VideoProcessingStatus.FAILED)
    storage.sizes[clip] = 5
    RetryVideoProcessing(
        SqlAlchemyClipProcessing(session), SqlAlchemyProcessingRecords(session), storage, FakeOutbox(),
        SqlAlchemyUnitOfWork(session), FakeAuditLog(),
    ).execute(clip, Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root"))
    assert read(size) == [5]


@pytest.mark.db
def test_a_clip_that_is_gone_is_told_apart_and_nothing_is_written(session, read) -> None:
    clips, gone = SqlAlchemyClipProcessing(session), uuid4()

    assert clips.state(gone) is None and clips.mark(gone, VideoProcessingStatus.READY) is False
    assert clips.save_processed(gone, ProcessedClip(1, 1, "16:9", 1.0, None, "x")) is False and clips.reset(gone) is False
    assert _process(session, gone) is None
    assert read(select(VideoVariantModel)) == [] == read(select(VideoProcessingErrorModel))


@pytest.mark.db
def test_the_files_of_several_clips_take_two_queries_and_go_with_their_clip(session, read, owner, engine) -> None:
    ready, broken, fresh = (_clip(session, owner) for _ in range(3))
    files, records = SqlAlchemyFilesOfClips(session), SqlAlchemyProcessingRecords(session)
    _process(session, ready, RuntimeError("first"), last_attempt=False)
    _process(session, ready)
    records.replace_variants(ready, FakeVideoTranscoder().transcode(ready).variants)  # replaced, not added
    _process(session, broken, RuntimeError("only"))

    queries: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda conn, cursor, statement, *rest: queries.append(statement))
    found = files.read([ready, broken, fresh])

    assert len(queries) == 2
    assert files.read([]) == {} and files.read([uuid4()]) == {}
    assert [variant.variant_type.value for variant in found[ready].variants] == ["low_h264"]
    assert (found[ready].latest_error.error_message, fresh in found) == ("first", False)
    assert (found[broken].latest_error.error_message, found[broken].variants) == ("only", [])

    SqlAlchemyVideoRepository(session).delete(ready)
    SqlAlchemyUnitOfWork(session).commit()
    assert read(select(VideoVariantModel)) == []
    assert [error.video_id for error in read(select(VideoProcessingErrorModel))] == [str(broken)]
