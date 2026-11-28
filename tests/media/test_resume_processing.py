import pytest

from app.modules.media.application.resume_processing import ResumeProcessing
from app.modules.media.public import ProcessingRequested, VideoProcessingStatus
from tests.factories import make_video
from tests.fakes import FakeMediaProcessingRepository, FakeOutbox, FakeUnitOfWork, FakeVideoRepository


@pytest.mark.unit
def test_only_unfinished_clips_without_a_running_flow_are_asked_again() -> None:
    pending, processing, busy, ready, failed = (
        make_video(processing_status=status)
        for status in (
            VideoProcessingStatus.PENDING,
            VideoProcessingStatus.PROCESSING,
            VideoProcessingStatus.PENDING,
            VideoProcessingStatus.READY,
            VideoProcessingStatus.FAILED,
        )
    )
    media = FakeMediaProcessingRepository(FakeVideoRepository([pending, processing, busy, ready, failed]))
    outbox, uow = FakeOutbox(), FakeUnitOfWork()

    resumed = ResumeProcessing(media, outbox, uow).execute({busy.id})

    assert set(resumed) == {pending.id, processing.id}
    assert {message.clip_id for message in outbox.messages} == {pending.id, processing.id}
    assert all(isinstance(message, ProcessingRequested) for message in outbox.messages)
    assert uow.commits == 1
    assert media.get_by_id(processing.id).processing_status == VideoProcessingStatus.PROCESSING  # the flow resets it
