from datetime import datetime
from uuid import UUID

from redis import Redis
from rq import Queue, Retry, Worker

try:
    from rq.job import Job
    from rq.registry import FailedJobRegistry, StartedJobRegistry
except ImportError:  # pragma: no cover - depends on RQ version
    Job = None
    FailedJobRegistry = None
    StartedJobRegistry = None

from app.modules.media.domain.operations import ProcessingQueueAdmin, QueueJob, QueueSummary
from app.modules.media.public import ProcessingSettings
from app.modules.settings.public import read_settings
from config.settings import VIDEO_PROCESSING_QUEUE_NAME, settings


class RqProcessingQueueAdmin(ProcessingQueueAdmin):
    """The RQ queue of the worker."""

    def __init__(self, redis_url: str | None = None, queue_name: str | None = None) -> None:
        self.connection = Redis.from_url(redis_url or settings.redis_url)
        self.queue = Queue(queue_name or VIDEO_PROCESSING_QUEUE_NAME, connection=self.connection)

    def summary(self) -> QueueSummary:
        try:
            self.connection.ping()
            return QueueSummary(
                reachable=True,
                detail="Healthy",
                queued=len(self.queue),
                started=self._registry_count(StartedJobRegistry),
                failed=self._registry_count(FailedJobRegistry),
                workers=Worker.count(connection=self.connection, queue=self.queue),
            )
        except Exception as error:
            return QueueSummary(reachable=False, detail=type(error).__name__)

    def jobs(self) -> list[QueueJob]:
        try:
            queued = [self._job_response(job, "queued") for job in self.queue.jobs]
            started = self._registry_jobs(StartedJobRegistry, "started")
            failed = self._registry_jobs(FailedJobRegistry, "failed")
        except Exception:
            return []

        return [job for job in queued + started + failed if job is not None]

    def delete_job(self, job_id: str) -> bool:
        if Job is None:
            return False
        try:
            job = Job.fetch(job_id, connection=self.connection)
        except Exception:
            return False
        job.delete()
        return True

    def requeue_job(self, job_id: str) -> QueueJob | None:
        if Job is None:
            return None
        try:
            job = Job.fetch(job_id, connection=self.connection)
        except Exception:
            return None

        video_id = self._video_id(job)
        if video_id == "-":
            return None

        # Retries come from the settings, as in RqVideoProcessingQueue. ``job.retry`` is RQ's method,
        # not the job's retry policy: passing it made every requeue fail after deleting the job.
        processing = read_settings(ProcessingSettings)
        try:
            job.delete()
            queued_job = self.queue.enqueue(
                "app.workers.video_processing.process_video_job",
                video_id,
                job_id=job_id,
                retry=Retry(max=processing.max_retries) if processing.max_retries else None,
                job_timeout=processing.job_timeout_seconds,
            )
        except Exception:
            return None

        return self._job_response(queued_job, "queued")

    def clear_failed_jobs(self) -> int:
        if FailedJobRegistry is None or Job is None:
            return 0
        registry = FailedJobRegistry(self.queue.name, connection=self.connection)
        deleted = 0
        for job_id in registry.get_job_ids():
            if self.delete_job(job_id):
                deleted += 1
        return deleted

    def _registry_count(self, registry_class) -> int:
        if registry_class is None:
            return 0
        return len(registry_class(self.queue.name, connection=self.connection))

    def _registry_jobs(self, registry_class, status: str) -> list[QueueJob]:
        if registry_class is None or Job is None:
            return []
        registry = registry_class(self.queue.name, connection=self.connection)
        jobs = []
        for job_id in registry.get_job_ids():
            try:
                job = Job.fetch(job_id, connection=self.connection)
            except Exception:
                continue
            response = self._job_response(job, status)
            if response is not None:
                jobs.append(response)
        return jobs

    def _job_response(self, job, status: str) -> QueueJob | None:
        if job is None:
            return None
        return QueueJob(
            id=str(job.id),
            video_id=self._video_id(job),
            status=status,
            attempts=self._attempts(job),
            enqueued_at=self._enqueued_at(job),
        )

    def _video_id(self, job) -> str:
        if getattr(job, "args", None):
            return str(job.args[0])
        if str(job.id).startswith("video-processing-"):
            value = str(job.id).removeprefix("video-processing-")
            try:
                UUID(value)
            except ValueError:
                return "-"
            return value
        return "-"

    def _attempts(self, job) -> int:
        meta = getattr(job, "meta", None) or {}
        if "attempt" in meta:
            try:
                return int(meta["attempt"])
            except (TypeError, ValueError):
                return 0
        return 0

    def _enqueued_at(self, job) -> datetime | None:
        return getattr(job, "enqueued_at", None) or getattr(job, "created_at", None)
