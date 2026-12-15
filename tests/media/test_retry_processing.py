from uuid import uuid4

import pytest

from app.modules.media.public import (
    ProcessingRequested,
    RetryVideoNotFoundError,
    RetryVideoProcessing,
    VideoAlreadyProcessedError,
    VideoNotFailedError,
)
from app.modules.videos.public import VideoProcessingStatus
from app.shared.domain.actor import Actor, Role
from tests.factories import make_video, make_video_variant
from tests.fakes import (
    FakeAuditLog,
    FakeClipProcessing,
    FakeProcessingRecords,
    FakeOutbox,
    FakeUnitOfWork,
    FakeVideoRepository,
    FakeVideoStorage,
)

ROOT = Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root")


def build(status: VideoProcessingStatus):
    video = make_video(processing_status=status)
    videos = FakeVideoRepository([video])
    parts = dict(storage=FakeVideoStorage(), outbox=FakeOutbox(), uow=FakeUnitOfWork(), audit=FakeAuditLog())
    parts["videos"] = videos
    videos.variants[video.id] = [make_video_variant(video_id=video.id)]
    retry = RetryVideoProcessing(
        FakeClipProcessing(videos), FakeProcessingRecords(videos),
        parts["storage"], parts["outbox"], parts["uow"], parts["audit"],
    )
    return video, retry, parts


@pytest.mark.unit
def test_failed_clip_is_reset_asked_again_and_audited_in_one_commit() -> None:
    video, retry, parts = build(VideoProcessingStatus.FAILED)

    retry.execute(video.id, ROOT)

    assert parts["videos"].get_by_id(video.id).processing_status == VideoProcessingStatus.PENDING
    assert parts["videos"].variants[video.id] == []
    assert parts["storage"].deleted_processing_outputs == [video.id]
    assert parts["outbox"].messages == [ProcessingRequested(clip_id=video.id)]
    [entry] = parts["audit"].entries
    assert (entry.action, entry.result, entry.actor_name) == ("video.processing.retry", "success", "root")
    assert entry.metadata == {"previous_status": "failed"}
    assert parts["uow"].commits == 1


@pytest.mark.unit
def test_ready_clip_is_never_processed_again() -> None:
    video, retry, parts = build(VideoProcessingStatus.READY)

    with pytest.raises(VideoAlreadyProcessedError, match="Video processing is already complete"):
        retry.execute(video.id, ROOT)

    assert parts["outbox"].messages == [] and parts["storage"].deleted_processing_outputs == []
    assert parts["audit"].entries == []


@pytest.mark.unit
@pytest.mark.parametrize("status", [VideoProcessingStatus.PENDING, VideoProcessingStatus.PROCESSING])
def test_a_clip_whose_flow_is_still_working_is_not_processed_twice(status) -> None:
    video, retry, parts = build(status)

    with pytest.raises(VideoNotFailedError, match="still in progress"):
        retry.execute(video.id, ROOT)

    assert parts["outbox"].messages == [] and parts["uow"].commits == 0
    assert parts["videos"].get_by_id(video.id).processing_status == status


@pytest.mark.unit
def test_unknown_clip() -> None:
    _, retry, _ = build(VideoProcessingStatus.FAILED)

    with pytest.raises(RetryVideoNotFoundError, match="Video not found"):
        retry.execute(uuid4(), ROOT)
