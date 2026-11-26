from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.media.application.queue_operations import (
    ClearFailedJobs,
    DeleteQueueJob,
    ListQueueJobs,
    ListWorkerEvents,
    QueueJobNotFoundError,
    QueuePermissionError,
    RequeueQueueJob,
)
from app.modules.media.domain.operations import QueueJob, WorkerEvent, WorkerEventFilters
from app.shared.domain.actor import Actor, Role
from tests.fakes import FakeAuditLog, FakeProcessingQueueAdmin, FakeUnitOfWork, FakeWorkerEventLog

ROOT = Actor(id=uuid4(), role=Role.SUPER_ADMIN, name="root")
BOSS = Actor(id=uuid4(), role=Role.ADMIN, name="boss")
VIDEO_ID = str(uuid4())


def _jobs():
    return FakeProcessingQueueAdmin(
        [
            QueueJob("job-1", VIDEO_ID, "failed", 2, datetime(2026, 11, 26, 10, 0)),
            QueueJob("job-2", VIDEO_ID, "queued", 0, None),
            QueueJob("orphan", "-", "failed", 1, None),
        ]
    )


@pytest.mark.unit
def test_list_queue_jobs_filters_by_status() -> None:
    assert [job.id for job in ListQueueJobs(_jobs()).execute("failed")] == ["job-1", "orphan"]
    assert len(ListQueueJobs(_jobs()).execute()) == 3


@pytest.mark.unit
@pytest.mark.parametrize(
    "build",
    [
        lambda q, uow, audit: RequeueQueueJob(q, FakeWorkerEventLog(), uow, audit).execute("job-1", BOSS),
        lambda q, uow, audit: DeleteQueueJob(q, uow, audit).execute("job-1", BOSS),
        lambda q, uow, audit: ClearFailedJobs(q, uow, audit).execute(BOSS),
    ],
)
def test_only_super_admins_act_on_the_queue(build) -> None:
    queue, audit = _jobs(), FakeAuditLog()

    with pytest.raises(QueuePermissionError):
        build(queue, FakeUnitOfWork(), audit)

    assert len(queue.jobs()) == 3 and audit.entries == []


@pytest.mark.unit
def test_requeue_audits_and_records_a_worker_event() -> None:
    queue, events, uow, audit = _jobs(), FakeWorkerEventLog(), FakeUnitOfWork(), FakeAuditLog()

    job = RequeueQueueJob(queue, events, uow, audit).execute("job-1", ROOT)

    assert job.status == "queued"
    [entry] = audit.entries
    assert (entry.action, entry.result, entry.actor_name, entry.metadata) == (
        "queue.job.requeue", "success", "root", {"video_id": VIDEO_ID}
    )
    [event] = events.recorded
    assert (event.event_type, event.job_id, event.message) == ("queue.job.requeued", "job-1", "Queue job requeued by root")
    assert uow.commits == 1


@pytest.mark.unit
@pytest.mark.parametrize("job_id", ["missing", "orphan"])
def test_a_job_that_cannot_be_requeued_is_audited_as_failed(job_id) -> None:
    audit, uow = FakeAuditLog(), FakeUnitOfWork()

    with pytest.raises(QueueJobNotFoundError, match="cannot be requeued"):
        RequeueQueueJob(_jobs(), FakeWorkerEventLog(), uow, audit).execute(job_id, ROOT)

    assert [(e.action, e.result) for e in audit.entries] == [("queue.job.requeue", "failed")]
    assert uow.commits == 1


@pytest.mark.unit
def test_delete_job_audits_success_and_failure() -> None:
    queue, audit = _jobs(), FakeAuditLog()
    DeleteQueueJob(queue, FakeUnitOfWork(), audit).execute("job-2", ROOT)

    with pytest.raises(QueueJobNotFoundError):
        DeleteQueueJob(queue, FakeUnitOfWork(), audit).execute("job-2", ROOT)

    assert [(e.action, e.result) for e in audit.entries] == [("queue.job.delete", "success"), ("queue.job.delete", "failed")]
    assert "job-2" not in {job.id for job in queue.jobs()}


@pytest.mark.unit
def test_clear_failed_jobs_reports_how_many() -> None:
    queue, audit = _jobs(), FakeAuditLog()

    assert ClearFailedJobs(queue, FakeUnitOfWork(), audit).execute(ROOT) == 2

    assert [job.id for job in queue.jobs()] == ["job-2"]
    assert audit.entries[0].metadata == {"deleted_jobs": 2}


@pytest.mark.unit
def test_list_worker_events_pages_newest_first() -> None:
    now = datetime(2026, 11, 26, 12, 0)
    events = [
        WorkerEvent(str(i), "video.processing.failed" if i % 2 else "video.processing.ready", "error" if i % 2 else "info",
                    f"message {i}", None, None, "jaimito_worker", None, now - timedelta(minutes=i))
        for i in range(5)
    ]

    page = ListWorkerEvents(FakeWorkerEventLog(events)).execute(WorkerEventFilters(level="error"), limit=1, offset=0)

    assert page.total == 2 and [event.id for event in page.items] == ["1"]
