from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.modules.media.domain.operations import NewWorkerEvent, WorkerEventFilters
from app.modules.media.infrastructure.worker_events import (
    SqlAlchemyWorkerEventLog,
    WorkerEventModel,
    record_worker_event_safely,
)


def _seed(session_factory, video_id) -> None:
    with session_factory() as setup:
        setup.add_all(
            [
                WorkerEventModel(event_type="video.processing.started", level="info", message="Started",
                                 video_id=str(video_id), job_id="job-1", worker_name="jaimito_worker",
                                 created_at=datetime(2026, 11, 26, 10, 0)),
                WorkerEventModel(event_type="video.processing.failed", level="error", message="FFmpeg exploded",
                                 video_id=str(video_id), job_id="job-1", worker_name="jaimito_worker",
                                 created_at=datetime(2026, 11, 26, 10, 5)),
                WorkerEventModel(event_type="discord.webhook.failed", level="warning", message="Discord down",
                                 worker_name="jaimito_worker", created_at=datetime(2026, 11, 26, 9, 0)),
            ]
        )
        setup.commit()


@pytest.mark.db
def test_list_filters_and_pages_newest_first(session, session_factory) -> None:
    video_id = uuid4()
    _seed(session_factory, video_id)
    log = SqlAlchemyWorkerEventLog(session)

    everything = log.list(WorkerEventFilters(), limit=2, offset=0)
    assert everything.total == 3
    assert [event.event_type for event in everything.items] == ["video.processing.failed", "video.processing.started"]
    assert log.list(WorkerEventFilters(), limit=2, offset=2).items[0].event_type == "discord.webhook.failed"

    assert log.list(WorkerEventFilters(level="error"), limit=10, offset=0).total == 1
    assert log.list(WorkerEventFilters(search="ffmpeg"), limit=10, offset=0).total == 1
    assert log.list(WorkerEventFilters(video_id=video_id), limit=10, offset=0).total == 2
    assert log.list(WorkerEventFilters(created_from=datetime(2026, 11, 26, 10, 0)), limit=10, offset=0).total == 2
    [failed] = log.list(WorkerEventFilters(event_type="video.processing.failed"), limit=10, offset=0).items
    assert failed.video_id == video_id and failed.job_id == "job-1"


@pytest.mark.db
def test_record_waits_for_the_commit_and_the_safe_variant_saves_alone(session, session_factory, read) -> None:
    SqlAlchemyWorkerEventLog(session).record(NewWorkerEvent(event_type="queue.job.requeued", message="Requeued"))
    assert read(select(WorkerEventModel)) == []
    session.commit()
    assert len(read(select(WorkerEventModel))) == 1

    record_worker_event_safely(NewWorkerEvent(event_type="video.processing.ready", message="Ready"), session_factory)
    assert len(read(select(WorkerEventModel))) == 2


@pytest.mark.db
def test_the_safe_variant_never_raises() -> None:
    def broken():
        raise RuntimeError("database down")

    record_worker_event_safely(NewWorkerEvent(event_type="x", message="y"), broken)
