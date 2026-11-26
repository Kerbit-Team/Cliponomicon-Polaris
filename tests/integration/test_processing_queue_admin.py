import os
from uuid import uuid4

import pytest
from redis import Redis

from app.modules.media.infrastructure.queue import RqVideoProcessingQueue, video_processing_job_id
from app.modules.media.infrastructure.queue_admin import RqProcessingQueueAdmin


@pytest.mark.integration
def test_requeue_keeps_the_job_and_gives_it_a_retry_policy() -> None:
    """B-124: requeueing used to fail after deleting the job, so the job was lost."""
    redis_url = os.getenv("REDIS_INTEGRATION_URL")
    if not redis_url:
        pytest.skip("Set REDIS_INTEGRATION_URL to run Redis integration tests")

    queue_name = f"video-processing-test-{uuid4()}"
    redis_connection = Redis.from_url(redis_url)
    redis_connection.ping()
    producer = RqVideoProcessingQueue(redis_url=redis_url, queue_name=queue_name)
    admin = RqProcessingQueueAdmin(redis_url=redis_url, queue_name=queue_name)
    video_id = uuid4()
    job_id = video_processing_job_id(video_id)

    try:
        producer.enqueue(video_id)

        requeued = admin.requeue_job(job_id)

        assert requeued is not None
        assert (requeued.id, requeued.video_id, requeued.status) == (job_id, str(video_id), "queued")
        assert [job.id for job in admin.jobs()] == [job_id]
        assert admin.requeue_job("missing-job") is None
        assert admin.delete_job(job_id) is True
        assert admin.jobs() == []
    finally:
        producer.queue.empty()
        redis_connection.delete(f"rq:queue:{queue_name}")
