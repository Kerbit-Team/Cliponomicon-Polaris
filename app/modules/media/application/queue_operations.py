"""Use cases to operate the processing queue and read the worker events (step 1.3c-3).

They used to live in the ``/admin`` routes. They moved here so that the API and
the backoffice apply the same rules: looking is for admins, acting on jobs is
for super admins, and every action is audited (also when it fails).
"""

from app.modules.media.domain.operations import (
    NewWorkerEvent,
    ProcessingQueueAdmin,
    QueueJob,
    QueueSummary,
    WorkerEvent,
    WorkerEventFilters,
    WorkerEventLog,
    WorkerEventPage,
)
from app.shared.domain.actor import Actor, Role
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork


class QueueOperationError(Exception):
    """Base of the errors below; ``str(error)`` is the message shown to the client."""


class QueuePermissionError(QueueOperationError):
    def __init__(self) -> None:
        super().__init__("Super admin role required")


class WorkerEventNotFoundError(QueueOperationError):
    def __init__(self) -> None:
        super().__init__("Worker event not found")


class QueueJobNotFoundError(QueueOperationError):
    def __init__(self, message: str = "Job not found") -> None:
        super().__init__(message)


def _require_super_admin(actor: Actor) -> None:
    if actor.role != Role.SUPER_ADMIN:
        raise QueuePermissionError()


def _audit(
    audit_log: AuditLog,
    actor: Actor,
    action: str,
    entity_type: str,
    entity_id: str,
    result: str = "success",
    metadata: dict | None = None,
) -> None:
    audit_log.record(
        AuditEntry(
            actor_id=actor.id,
            actor_name=actor.display_name,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            metadata=metadata or {},
            result=result,
        )
    )


class ListQueueJobs:
    def __init__(self, queue_admin: ProcessingQueueAdmin) -> None:
        self.queue_admin = queue_admin

    def execute(self, status: str | None = None) -> list[QueueJob]:
        jobs = self.queue_admin.jobs()
        return [job for job in jobs if status is None or job.status == status]


class RequeueQueueJob:
    def __init__(
        self,
        queue_admin: ProcessingQueueAdmin,
        worker_event_log: WorkerEventLog,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
    ) -> None:
        self.queue_admin = queue_admin
        self.worker_event_log = worker_event_log
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, job_id: str, actor: Actor) -> QueueJob:
        """Put a job back in the queue.

        Why it exists:
            Only super admins act on the queue. The attempt is audited either
            way, and a worker event records who requeued it.

        Raises:
            QueuePermissionError, QueueJobNotFoundError.
        """
        _require_super_admin(actor)
        job = self.queue_admin.requeue_job(job_id)
        if job is None:
            _audit(self.audit_log, actor, "queue.job.requeue", "queue_job", job_id, "failed",
                   {"reason": "not_found_or_unqueueable"})
            self.unit_of_work.commit()
            raise QueueJobNotFoundError("Job not found or cannot be requeued")
        _audit(self.audit_log, actor, "queue.job.requeue", "queue_job", job_id, metadata={"video_id": job.video_id})
        self.worker_event_log.record(
            NewWorkerEvent(
                event_type="queue.job.requeued",
                message=f"Queue job requeued by {actor.display_name}",
                video_id=job.video_id if job.video_id != "-" else None,
                job_id=job_id,
                metadata={"actor_user_id": str(actor.id)},
            )
        )
        self.unit_of_work.commit()
        return job


class DeleteQueueJob:
    def __init__(self, queue_admin: ProcessingQueueAdmin, unit_of_work: UnitOfWork, audit_log: AuditLog) -> None:
        self.queue_admin = queue_admin
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, job_id: str, actor: Actor) -> None:
        """Raises ``QueuePermissionError`` or ``QueueJobNotFoundError`` (audited too)."""
        _require_super_admin(actor)
        if not self.queue_admin.delete_job(job_id):
            _audit(self.audit_log, actor, "queue.job.delete", "queue_job", job_id, "failed", {"reason": "not_found"})
            self.unit_of_work.commit()
            raise QueueJobNotFoundError()
        _audit(self.audit_log, actor, "queue.job.delete", "queue_job", job_id)
        self.unit_of_work.commit()


class ClearFailedJobs:
    def __init__(self, queue_admin: ProcessingQueueAdmin, unit_of_work: UnitOfWork, audit_log: AuditLog) -> None:
        self.queue_admin = queue_admin
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log

    def execute(self, actor: Actor) -> int:
        """Delete every failed job; returns how many. Raises ``QueuePermissionError``."""
        _require_super_admin(actor)
        deleted = self.queue_admin.clear_failed_jobs()
        _audit(self.audit_log, actor, "queue.failed_jobs.clear", "queue", "failed_jobs", metadata={"deleted_jobs": deleted})
        self.unit_of_work.commit()
        return deleted


class ListWorkerEvents:
    def __init__(self, worker_event_log: WorkerEventLog) -> None:
        self.worker_event_log = worker_event_log

    def execute(self, filters: WorkerEventFilters, *, limit: int = 100, offset: int = 0) -> WorkerEventPage:
        return self.worker_event_log.list(filters, limit=limit, offset=offset)


class GetWorkerEvent:
    def __init__(self, worker_event_log: WorkerEventLog) -> None:
        self.worker_event_log = worker_event_log

    def execute(self, event_id: str) -> WorkerEvent:
        """Raises ``WorkerEventNotFoundError``."""
        event = self.worker_event_log.get(event_id)
        if event is None:
            raise WorkerEventNotFoundError()
        return event


class GetQueueSummary:
    def __init__(self, queue_admin: ProcessingQueueAdmin) -> None:
        self.queue_admin = queue_admin

    def execute(self) -> QueueSummary:
        return self.queue_admin.summary()
