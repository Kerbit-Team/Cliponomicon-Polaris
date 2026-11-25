from uuid import uuid4

import pytest

from app.modules.media.public import (
    ProcessingQueueUnavailableError,
    RetryVideoNotFoundError,
    RetryVideoProcessing,
    VideoAlreadyProcessedError,
    VideoProcessingStatus,
)
from app.shared.domain.actor import Actor, Role
from tests.factories import make_video
from tests.fakes import (
    FakeAuditLog,
    FakeMediaProcessingRepository,
    FakeUnitOfWork,
    FakeVideoProcessingQueue,
    FakeVideoRepository,
    FakeVideoStorage,
)

ROOT = Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root")


def build(status: VideoProcessingStatus, queue_error: Exception | None = None):
    video = make_video(processing_status=status)
    videos = FakeVideoRepository([video])
    parts = dict(
        storage=FakeVideoStorage(),
        queue=FakeVideoProcessingQueue(error=queue_error),
        uow=FakeUnitOfWork(),
        audit=FakeAuditLog(),
    )
    parts["media"] = FakeMediaProcessingRepository(videos)
    retry = RetryVideoProcessing(
        parts["media"], parts["storage"], parts["queue"], parts["uow"], parts["audit"]
    )
    return video, retry, parts


@pytest.mark.unit
def test_failed_clip_is_reset_queued_and_audited() -> None:
    video, retry, parts = build(VideoProcessingStatus.FAILED)

    result = retry.execute(video.id, ROOT)

    assert result.processing_status == VideoProcessingStatus.PENDING
    assert parts["storage"].deleted_processing_outputs == [video.id]
    assert parts["queue"].enqueued == [video.id] and parts["queue"].force_flags == [True]
    [entry] = parts["audit"].entries
    assert (entry.action, entry.result, entry.actor_name) == ("video.processing.retry", "success", "root")
    assert entry.metadata == {"previous_status": "failed"}


@pytest.mark.unit
def test_ready_clip_is_never_processed_again() -> None:
    video, retry, parts = build(VideoProcessingStatus.READY)

    with pytest.raises(VideoAlreadyProcessedError, match="Video processing is already complete"):
        retry.execute(video.id, ROOT)

    assert parts["queue"].enqueued == [] and parts["storage"].deleted_processing_outputs == []
    assert parts["audit"].entries == []


@pytest.mark.unit
def test_unknown_clip() -> None:
    _, retry, _ = build(VideoProcessingStatus.FAILED)

    with pytest.raises(RetryVideoNotFoundError, match="Video not found"):
        retry.execute(uuid4(), ROOT)


@pytest.mark.unit
def test_queue_down_leaves_the_clip_pending_and_audits_the_failure() -> None:
    video, retry, parts = build(VideoProcessingStatus.FAILED, queue_error=ConnectionError("redis down"))

    with pytest.raises(ProcessingQueueUnavailableError):
        retry.execute(video.id, ROOT)

    assert parts["media"].get_by_id(video.id).processing_status == VideoProcessingStatus.PENDING
    assert parts["uow"].commits >= 1
    [entry] = parts["audit"].entries
    assert (entry.result, entry.metadata["reason"]) == ("failed", "ConnectionError")
