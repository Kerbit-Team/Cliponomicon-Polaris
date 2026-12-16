"""The clip processing flow end to end, on the fake bus (B-089).

upload → outbox → relay → orchestrator → ``media.clip.process`` → runner → result →
``notifications.discord.clip_ready`` → runner → result → ``clippers.profile.refresh`` → runner → result → flow completed.
"""

from contextlib import contextmanager
from uuid import UUID

import pytest
from sqlalchemy import select

from app.modules.clippers.application.profiles import RefreshClippers
from app.modules.clippers.infrastructure.repository import SqlAlchemyClipperProfileRepository
from app.modules.clippers.public import RefreshClipperProfile
from app.modules.clippers.wiring import _AccountsClipperUsers, _VideosPublicClips
from app.modules.media.application.process_clip import ProcessClipHandler
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.domain.media import OriginalMissingError
from app.modules.videos.public import VideoProcessingStatus
from app.modules.media.infrastructure.repository import SqlAlchemyFilesOfClips, SqlAlchemyProcessingRecords
from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
from app.modules.media.public import ProcessClip
from app.modules.notifications.application.notices import DiscordConfig, Notices
from app.modules.notifications.infrastructure.repository import SqlAlchemyDeliveryRepository
from app.modules.notifications.public import NotifyClipReady
from app.modules.accounts.wiring import get_user_names
from app.modules.notifications.wiring import _VideosShareableClips
from app.shared.infrastructure.db.types import utc_now
from app.modules.orchestration.domain.model import FlowStatus
from app.modules.orchestration.infrastructure.models import FlowModel, FlowStepModel
from app.modules.orchestration.infrastructure.service import OrchestratorService
from app.modules.orchestration.public import OrchestrationSettings
from app.modules.orchestration.wiring import build_orchestrator
from app.shared.domain.jobs import JobRoute
from app.shared.domain.messaging import StreamLimits
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.jobs import JobRunner
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel
from app.shared.infrastructure.messaging.relay import OutboxRelay, RelayConfig
from tests.db.builders import sql_check_access
from tests.db.test_unit_of_work import _upload
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from tests.fakes import FakeDistributedLock, FakeEventBus, FakeVideoStorage, FakeVideoTranscoder


class RecordingChannel:
    """A Discord webhook that keeps the clip of each /share link it is sent."""

    def __init__(self) -> None:
        self.notified: list[UUID] = []

    def post(self, webhook_url: str, content: str) -> None:
        self.notified.append(UUID(content.rsplit("/share/", 1)[1]))


CONFIG = DiscordConfig(True, "https://discord.example/clips", None, "https://api.example.com")


class Stack:
    def __init__(self, session_factory, transcoder) -> None:
        bus = FakeEventBus()
        bus.ensure_streams(StreamLimits())
        self.notifier = RecordingChannel()

        @contextmanager
        def open_process():
            with session_factory() as session:
                yield ProcessVideo(
                    SqlAlchemyClipProcessing(session), SqlAlchemyProcessingRecords(session), transcoder,
                    FakeVideoStorage(), SqlAlchemyUnitOfWork(session),
                )

        def notify(order: NotifyClipReady) -> None:
            with session_factory() as session:
                Notices(
                    SqlAlchemyDeliveryRepository(session),
                    _VideosShareableClips(
                        SqlAlchemyVideoRepository(session), sql_check_access(session), FakeVideoStorage(), get_user_names(session)
                    ),
                    self.notifier,
                    SqlAlchemyUnitOfWork(session),
                    lambda: CONFIG,
                    utc_now,
                ).clip_ready(order.clip_id, order.last_attempt)

        def refresh(order: RefreshClipperProfile) -> None:
            with session_factory() as session:
                RefreshClippers(
                    SqlAlchemyClipperProfileRepository(session),
                    _VideosPublicClips(SqlAlchemyVideoRepository(session), sql_check_access(session)),
                    _AccountsClipperUsers(get_user_names(session)),
                    SqlAlchemyUnitOfWork(session),
                ).refresh(user_id=order.user_id, clip_id=order.clip_id)

        self.relay = OutboxRelay(session_factory, bus, FakeDistributedLock(), lambda: RelayConfig())
        self.orchestrator = OrchestratorService(
            session_factory, bus, FakeDistributedLock(), build_orchestrator, SqlAlchemyUnitOfWork
        )
        self.runner = JobRunner(
            session_factory,
            bus,
            [JobRoute(ProcessClip, ProcessClipHandler(open_process).execute), JobRoute(NotifyClipReady, notify),
             JobRoute(RefreshClipperProfile, refresh)],
            SqlAlchemyUnitOfWork,
            lambda: 30,
        )

    def drive(self, hops: int = 3) -> None:
        for _ in range(hops):
            self.relay.publish_pending()
            self.orchestrator.round()
            self.relay.publish_pending()
            self.runner.round()


def _flow(session, clip_id):
    flows = [flow for flow in session.scalars(select(FlowModel)) if flow.context == {"clip_id": str(clip_id)}]
    [flow] = [flow for flow in flows if flow.flow_type == "media.clip.processing"]
    steps = session.scalars(
        select(FlowStepModel).where(FlowStepModel.flow_id == flow.id).order_by(FlowStepModel.position)
    ).all()
    return flow, steps


def _status(session, clip_id):
    return SqlAlchemyClipProcessing(session).state(clip_id).processing_status


@pytest.mark.db
def test_an_upload_is_processed_announced_and_its_flow_completed(session_factory, owner) -> None:
    transcoder = FakeVideoTranscoder()
    stack = Stack(session_factory, transcoder)
    with session_factory() as session:
        clip = _upload(session, UUID(owner.id))

    stack.drive(hops=4)

    assert transcoder.transcoded == [clip.id]
    assert stack.notifier.notified == [clip.id]
    with session_factory() as session:
        assert _status(session, clip.id) == VideoProcessingStatus.READY
        flow, steps = _flow(session, clip.id)
        assert flow.status == FlowStatus.COMPLETED.value
        assert [(step.name, step.status, step.attempts) for step in steps] == [
            ("process", "succeeded", 1),
            ("notify_discord", "succeeded", 1),
            ("refresh_clipper", "succeeded", 1),
        ]
        profile = SqlAlchemyClipperProfileRepository(session).get(UUID(owner.id))
        assert (profile.clip_count, profile.last_clip_at is not None) == (1, True)  # a new public clip counts
        orders = [
            row.envelope["data"]
            for row in session.scalars(select(OutboxMessageModel).order_by(OutboxMessageModel.sequence))
            if row.message_type == "media.clip.process"
        ]
        assert orders == [{"clip_id": str(clip.id), "attempt": 1, "last_attempt": False}]


@pytest.mark.db
def test_a_temporary_failure_leaves_the_clip_pending_while_a_retry_will_come(session_factory, owner) -> None:
    stack = Stack(session_factory, FakeVideoTranscoder(error=RuntimeError("ffmpeg crashed")))
    with session_factory() as session:
        clip = _upload(session, UUID(owner.id))

    stack.drive()

    with session_factory() as session:
        assert _status(session, clip.id) == VideoProcessingStatus.PENDING
        flow, [process, notify, _] = _flow(session, clip.id)
        assert (flow.status, process.status, process.attempts) == (FlowStatus.RUNNING.value, "waiting", 1)
        assert "ffmpeg crashed" in process.last_error and notify.status == "pending"
        error = SqlAlchemyFilesOfClips(session).read([clip.id])[clip.id].latest_error
        assert (error.error_type, error.attempt) == ("RuntimeError", 1)


@pytest.mark.db
def test_the_last_attempt_leaves_the_clip_failed(session_factory, owner, configure) -> None:
    configure(OrchestrationSettings, max_retries=0)
    stack = Stack(session_factory, FakeVideoTranscoder(error=RuntimeError("ffmpeg crashed")))
    with session_factory() as session:
        clip = _upload(session, UUID(owner.id))

    stack.drive()

    with session_factory() as session:
        assert _status(session, clip.id) == VideoProcessingStatus.FAILED
        flow, [process, *_] = _flow(session, clip.id)
        assert (flow.status, process.status) == (FlowStatus.DEAD.value, "dead")


@pytest.mark.db
def test_a_missing_original_fails_at_once_without_retries(session_factory, owner) -> None:
    transcoder = FakeVideoTranscoder(error=OriginalMissingError("no original"))
    stack = Stack(session_factory, transcoder)
    with session_factory() as session:
        clip = _upload(session, UUID(owner.id))

    stack.drive()

    assert transcoder.transcoded == [clip.id] and stack.notifier.notified == []
    with session_factory() as session:
        assert _status(session, clip.id) == VideoProcessingStatus.FAILED
        flow, [process, *_] = _flow(session, clip.id)
        assert (flow.status, process.status, process.attempts) == (FlowStatus.DEAD.value, "dead", 1)


@pytest.mark.db
def test_reprocessing_a_failed_clip_starts_the_same_flow_again(session_factory, owner) -> None:
    from app.modules.media.public import RetryVideoProcessing
    from app.shared.domain.actor import Actor, Role
    from app.shared.infrastructure.audit import SqlAlchemyAuditLog
    from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox
    from tests.fakes import FakeVideoStorage

    transcoder = FakeVideoTranscoder(error=OriginalMissingError("no original yet"))
    stack = Stack(session_factory, transcoder)
    with session_factory() as session:
        clip = _upload(session, UUID(owner.id))
    stack.drive()
    transcoder.error = None

    with session_factory() as session:
        RetryVideoProcessing(
            SqlAlchemyClipProcessing(session),
            SqlAlchemyProcessingRecords(session),
            FakeVideoStorage(),
            SqlAlchemyOutbox(session),
            SqlAlchemyUnitOfWork(session),
            SqlAlchemyAuditLog(session),
        ).execute(clip.id, Actor(id=UUID(owner.id), role=Role.SUPER_ADMIN, name="root"))
    stack.drive(hops=4)

    with session_factory() as session:
        assert _status(session, clip.id) == VideoProcessingStatus.READY
        flows = session.scalars(
            select(FlowModel).where(FlowModel.flow_type == "media.clip.processing").order_by(FlowModel.created_at)
        ).all()
        assert [flow.status for flow in flows] == [FlowStatus.DEAD.value, FlowStatus.COMPLETED.value]


@pytest.mark.db
def test_the_resume_command_restarts_only_clips_no_running_flow_handles(session_factory, owner) -> None:
    """V1 leftovers and clips whose flow died get a new flow; running twice changes nothing (step 1.8b)."""
    import io

    from app.bootstrap.cli import main
    from app.modules.accounts.entrypoints.cli import ConsoleIO

    transcoder = FakeVideoTranscoder()
    stack = Stack(session_factory, transcoder)
    with session_factory() as session:
        running = _upload(session, UUID(owner.id))  # its flow is started below and never answered
        leftover = _upload(session, UUID(owner.id))
        ready = _upload(session, UUID(owner.id))
    with session_factory() as session:  # the V1 clips had no flow: forget their outbox rows
        rows = session.scalars(select(OutboxMessageModel).where(OutboxMessageModel.message_type == "videos.clip.created"))
        for row in rows:
            if row.envelope["data"]["clip_id"] != str(running.id):
                session.delete(row)
        SqlAlchemyClipProcessing(session).mark(leftover.id, VideoProcessingStatus.PROCESSING)
        session.commit()
    stack.relay.publish_pending()
    stack.orchestrator.round()  # the running clip's flow, with its order still unanswered
    with session_factory() as session:
        SqlAlchemyClipProcessing(session).mark(ready.id, VideoProcessingStatus.READY)
        session.commit()

    def run() -> str:
        terminal = ConsoleIO(stdin=io.StringIO(), stdout=io.StringIO(), stderr=io.StringIO())
        assert main(["media", "resume-processing"], terminal, session_factory) == 0
        return terminal.stdout.getvalue()

    first = run()
    assert "again: 1." in first and str(leftover.id) in first
    assert "again: 1." in run()  # run again before the orchestrator saw the first request (as on the stack)
    stack.relay.publish_pending()
    stack.orchestrator.round()  # starts one flow for the leftover and ignores the second request
    assert "again: 0." in run()  # both now have a running flow

    stack.drive(hops=6)  # two flows of two steps each
    with session_factory() as session:
        assert {_status(session, clip.id) for clip in (running, leftover, ready)} == {VideoProcessingStatus.READY}
        flows = [flow for flow in session.scalars(select(FlowModel)) if flow.flow_type == "media.clip.processing"]
        assert sorted(flow.context["clip_id"] for flow in flows) == sorted([str(running.id), str(leftover.id)])
    assert sorted(stack.notifier.notified) == sorted([running.id, leftover.id])  # one notice each
