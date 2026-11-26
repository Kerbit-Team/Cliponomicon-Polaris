from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.modules.admin.entrypoints.schemas import (
    AdminDashboardResponse,
    AdminDashboardTotalsResponse,
    AdminServiceStatusResponse,
    AdminUserDetailResponse,
    AdminUserResponse,
    AdminVideoDetailResponse,
    AdminVideoSummaryResponse,
    AdminWorkerEventResponse,
)
from app.modules.admin.wiring import (
    get_admin_event_recorder,
    get_admin_queue_inspector,
    get_admin_read_model,
)
from app.modules.accounts.wiring import get_current_user, require_admin, require_super_admin
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.media.wiring import get_video_processing_queue, get_video_storage
from app.modules.videos.wiring import get_video_repository

from app.modules.media.wiring import get_processing_queue_admin
from app.shared.domain.audit import AuditRecord
from app.shared.wiring import get_audit_trail
from tests.fakes import FakeAuditTrail, FakeProcessingQueueAdmin, FakeVideoProcessingQueue, FakeVideoRepository, FakeVideoStorage


class FakeAdminReadModel:
    def __init__(self) -> None:
        self.video_id = uuid4()
        self.owner_id = uuid4()
        self.video = AdminVideoSummaryResponse(
            id=self.video_id,
            title="Boss clip",
            owner_username="alice",
            owner_id=self.owner_id,
            processing_status=VideoProcessingStatus.FAILED,
            visibility="public",
            duration_seconds=None,
            source_created_at=None,
            created_at=datetime(2026, 6, 11, tzinfo=timezone.utc),
            latest_processing_error=None,
        )
        self.detail = AdminVideoDetailResponse(
            **self.video.model_dump(),
            original_filename="clip.mp4",
            width=None,
            height=None,
            thumbnail_path=None,
            variants=[],
        )

    def dashboard(self):
        return AdminDashboardResponse(
            totals=AdminDashboardTotalsResponse(
                videos=1,
                pending=0,
                processing=0,
                ready=0,
                failed=1,
                queued_jobs=1,
                active_jobs=0,
                failed_jobs=0,
            ),
            services=[
                AdminServiceStatusResponse(name="API", status="ok", detail="Responding")
            ],
            recent_failures=[self.video],
            recent_uploads=[self.video],
        )

    def list_videos(self, **_kwargs):
        return [self.video]

    def get_video(self, _video_id):
        return self.detail

    def worker_events(self, **_kwargs):
        return [
            AdminWorkerEventResponse(
                id="evt-1",
                event_type="video.processing.failed",
                level="error",
                message="boom",
                video_id=self.video_id,
                job_id="job-1",
                worker_name="jaimito_worker",
                created_at=datetime(2026, 6, 11, tzinfo=timezone.utc),
            )
        ]

    def users(self, **_kwargs):
        return [
            AdminUserResponse(
                id=self.owner_id,
                username="alice",
                display_name="Alice",
                role="user",
                is_active=True,
                video_count=1,
            )
        ]

    def get_user(self, _user_id):
        return AdminUserDetailResponse(
            **self.users()[0].model_dump(),
            last_login_at=None,
            created_at=datetime(2026, 6, 11, tzinfo=timezone.utc),
            updated_at=datetime(2026, 6, 11, tzinfo=timezone.utc),
            recent_videos=[self.video],
        )

    def audit_entries(self, **_kwargs):
        return []

    def raw_logs(self, **_kwargs):
        return []


class FakeAdminQueueInspector:
    def summary(self):
        from app.modules.media.domain.operations import QueueSummary

        return QueueSummary(reachable=True, detail="Healthy", queued=1)

    def jobs(self):
        return []


class FakeAdminEventRecorder:
    def __init__(self) -> None:
        self.worker_events = []
        self.audit_entries = []

    def worker_event(self, **kwargs) -> None:
        self.worker_events.append(kwargs)

    def audit(self, **kwargs) -> None:
        self.audit_entries.append(kwargs)


@pytest.mark.http
def test_admin_routes_require_admin_role(app, client, user_factory) -> None:
    user = user_factory(role="user")
    app.dependency_overrides[get_current_user] = lambda: user

    response = client.get("/admin/dashboard")

    assert response.status_code == 403


@pytest.mark.http
def test_admin_dashboard_and_videos_return_backoffice_contract(
    app,
    client,
    user_factory,
) -> None:
    admin = user_factory(role="admin")
    read_model = FakeAdminReadModel()
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_admin_read_model] = lambda: read_model

    dashboard_response = client.get("/admin/dashboard")
    videos_response = client.get("/admin/videos")
    detail_response = client.get(f"/admin/videos/{read_model.video_id}")
    events_response = client.get("/admin/worker/events")
    users_response = client.get("/admin/users", params={"username": "ali"})
    user_detail_response = client.get(f"/admin/users/{read_model.owner_id}")

    assert dashboard_response.status_code == 200
    assert dashboard_response.json()["totals"]["queuedJobs"] == 1
    assert dashboard_response.json()["recentFailures"][0]["ownerUsername"] == "alice"
    assert videos_response.status_code == 200
    assert videos_response.json()[0]["processingStatus"] == "failed"
    assert detail_response.status_code == 200
    assert detail_response.json()["originalFilename"] == "clip.mp4"
    assert events_response.status_code == 200
    assert events_response.json()[0]["workerName"] == "jaimito_worker"
    assert users_response.status_code == 200
    assert users_response.json()[0]["videoCount"] == 1
    assert user_detail_response.status_code == 200
    assert user_detail_response.json()["recentVideos"][0]["title"] == "Boss clip"


@pytest.mark.http
def test_admin_config_returns_safe_configuration_only(app, client, user_factory) -> None:
    admin = user_factory(role="admin")
    app.dependency_overrides[require_admin] = lambda: admin

    response = client.get("/admin/config")

    assert response.status_code == 200
    payload = response.json()
    keys = {entry["key"] for entry in payload}
    assert "app_env" in keys
    assert "max_video_size_bytes" not in keys  # edited in the new backoffice since step 1.3b
    assert "database_url" not in keys
    assert "secret_key" not in keys
    assert "super_admin_password" not in keys
    assert "discord_webhook_url" not in keys
    assert all("url" not in entry["key"].lower() for entry in payload)
    assert all("secret" not in entry["key"].lower() for entry in payload)
    assert all("password" not in entry["key"].lower() for entry in payload)
    assert all("key" not in entry["key"].lower() for entry in payload)


@pytest.mark.http
def test_admin_queue_and_audit_endpoints(
    app,
    client,
    user_factory,
) -> None:
    admin = user_factory(role="admin")
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_admin_read_model] = lambda: FakeAdminReadModel()
    app.dependency_overrides[get_admin_queue_inspector] = lambda: FakeAdminQueueInspector()
    app.dependency_overrides[get_processing_queue_admin] = lambda: FakeProcessingQueueAdmin()
    app.dependency_overrides[get_audit_trail] = lambda: FakeAuditTrail(
        [AuditRecord("a1", "u1", "root", "user.delete", "user", "u2", "success", {"username": "ana"}, datetime(2026, 11, 26))]
    )

    queue_response = client.get("/admin/queue/jobs")
    audit_response = client.get("/admin/audit")

    assert queue_response.status_code == 200
    assert queue_response.json() == []
    assert audit_response.status_code == 200
    [entry] = audit_response.json()
    assert (entry["actorUsername"], entry["action"], entry["entity"], entry["result"]) == (
        "root", "user.delete", "user:u2", "success"
    )


@pytest.mark.http
def test_admin_retry_requires_super_admin_and_requeues_video(
    app,
    client,
    user_factory,
    video_factory,
) -> None:
    super_admin = user_factory(role="super_admin")
    video_repository = FakeVideoRepository()
    video_storage = FakeVideoStorage()
    queue = FakeVideoProcessingQueue()
    event_recorder = FakeAdminEventRecorder()
    video = video_repository.add(
        video_factory(processing_status=VideoProcessingStatus.FAILED)
    )
    read_model = FakeAdminReadModel()
    read_model.video_id = video.id
    app.dependency_overrides[require_super_admin] = lambda: super_admin
    app.dependency_overrides[get_admin_read_model] = lambda: read_model
    app.dependency_overrides[get_admin_event_recorder] = lambda: event_recorder
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_video_storage] = lambda: video_storage
    app.dependency_overrides[get_video_processing_queue] = lambda: queue

    response = client.post(f"/admin/videos/{video.id}/processing/retry")

    assert response.status_code == 200
    assert video_storage.deleted_processing_outputs == [video.id]
    assert video_repository.reset == [video.id]
    assert queue.enqueued == [video.id]
    assert queue.force_flags == [True]
    assert event_recorder.audit_entries[0]["action"] == "processing.retry.requested"
    assert event_recorder.audit_entries[0]["result"] == "success"
    assert event_recorder.worker_events[0]["event_type"] == "processing.retry.requested"


@pytest.mark.http
def test_admin_queue_actions_keep_their_contract(app, client, user_factory, audit_log) -> None:
    from uuid import uuid4

    from app.modules.media.domain.operations import QueueJob
    from app.modules.media.wiring import get_worker_event_log
    from tests.fakes import FakeWorkerEventLog

    super_admin = user_factory(role="super_admin")
    video_id = str(uuid4())
    queue = FakeProcessingQueueAdmin(
        [QueueJob("job-1", video_id, "failed", 1, None), QueueJob("job-2", video_id, "failed", 1, None)]
    )
    app.dependency_overrides[require_super_admin] = lambda: super_admin
    app.dependency_overrides[get_processing_queue_admin] = lambda: queue
    app.dependency_overrides[get_worker_event_log] = lambda: FakeWorkerEventLog()

    requeued = client.post("/admin/queue/jobs/job-1/requeue")
    missing = client.post("/admin/queue/jobs/nope/requeue")
    deleted = client.delete("/admin/queue/jobs/job-1")
    not_found = client.delete("/admin/queue/jobs/nope")
    cleared = client.delete("/admin/queue/failed-jobs")

    assert requeued.status_code == 200
    assert requeued.json() == {"id": "job-1", "videoId": video_id, "status": "queued", "attempts": 1, "enqueuedAt": None}
    assert (missing.status_code, missing.json()["detail"]) == (404, "Job not found or cannot be requeued")
    assert deleted.status_code == 204
    assert (not_found.status_code, not_found.json()["detail"]) == (404, "Job not found")
    assert cleared.status_code == 204 and queue.jobs() == []
    assert [entry.action for entry in audit_log.entries] == [
        "queue.job.requeue", "queue.job.requeue", "queue.job.delete", "queue.job.delete", "queue.failed_jobs.clear"
    ]
