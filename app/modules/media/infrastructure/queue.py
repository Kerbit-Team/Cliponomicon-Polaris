from uuid import UUID

from redis import Redis
from rq import Queue, Retry

from app.modules.media.domain.ports import VideoProcessingQueue
from config.settings import VIDEO_PROCESSING_QUEUE_NAME, settings


def video_processing_job_id(video_id: UUID) -> str:
    return f"video-processing-{video_id}"


class RqVideoProcessingQueue(VideoProcessingQueue):
    def __init__(
        self,
        redis_url: str | None = None,
        queue_name: str | None = None,
        *,
        max_retries: int = 3,
        job_timeout_seconds: int = 900,
    ) -> None:
        # Retries and timeout come from ProcessingSettings (backoffice), passed in by the wiring or the worker.
        self.max_retries = max_retries
        self.job_timeout_seconds = job_timeout_seconds
        self.connection = Redis.from_url(redis_url or settings.redis_url)
        self.queue = Queue(
            queue_name or VIDEO_PROCESSING_QUEUE_NAME,
            connection=self.connection,
        )

    def enqueue(self, video_id: UUID, *, force: bool = False) -> None:
        job_id = video_processing_job_id(video_id)
        existing_job = self.queue.fetch_job(job_id)
        if not force and existing_job is not None and existing_job.get_status() in {
            "queued",
            "started",
            "deferred",
            "scheduled",
        }:
            return
        if existing_job is not None:
            existing_job.delete()

        self.queue.enqueue(
            "app.workers.video_processing.process_video_job",
            str(video_id),
            job_id=job_id,
            retry=Retry(max=self.max_retries) if self.max_retries else None,
            job_timeout=self.job_timeout_seconds,
        )
