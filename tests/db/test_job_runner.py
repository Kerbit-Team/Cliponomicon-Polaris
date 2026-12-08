import time
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.modules.media.application.delete_clip_files import DeleteClipFilesHandler
from app.modules.media.public import DeleteClipFiles
from app.modules.orchestration.domain.model import FlowStatus
from app.modules.orchestration.infrastructure.models import FlowModel
from app.modules.orchestration.infrastructure.service import OrchestratorService
from app.modules.orchestration.wiring import build_orchestrator
from app.modules.videos.application.delete_video import DeleteVideo
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.domain.events import Envelope
from app.shared.domain.jobs import JobRoute, PermanentJobError
from app.shared.domain.messaging import StreamLimits
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.jobs import CONSUMER, JobRunner
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel
from app.shared.infrastructure.messaging.relay import OutboxRelay, RelayConfig
from tests.db.test_unit_of_work import _upload
from tests.fakes import FakeDistributedLock, FakeEventBus, FakeVideoStorage


def _order(clip_id: UUID | None = None) -> Envelope:
    return Envelope.wrap(
        DeleteClipFiles(clip_id=clip_id or uuid4()),
        correlation_id="chain-9",
        causation_id="cause-1",
    )


def _runner(session_factory, bus, handler, heartbeat: float = 30) -> JobRunner:
    return JobRunner(
        session_factory,
        bus,
        [JobRoute(DeleteClipFiles, handler)],
        SqlAlchemyUnitOfWork,
        lambda: heartbeat,
    )


def _bus() -> FakeEventBus:
    bus = FakeEventBus()
    bus.ensure_streams(StreamLimits())
    return bus


def _results(read):
    return [
        (row.message_type, row.envelope)
        for row in read(
            select(OutboxMessageModel).order_by(OutboxMessageModel.sequence)
        )
    ]


@pytest.mark.db
def test_a_job_that_works_reports_success_with_the_chain_of_its_order(
    session_factory, read
):
    bus, done = _bus(), []
    order = _order()
    bus.publish(DeleteClipFiles.subject(), order)

    assert _runner(session_factory, bus, done.append).round() is True

    assert done == [DeleteClipFiles.model_validate(order.data)]
    [(kind, envelope)] = _results(read)
    assert kind == "worker.job.succeeded" and envelope["data"] == {
        "job_id": order.id,
        "job_type": "media.files.delete",
    }
    assert (envelope["correlationid"], envelope["causationid"]) == ("chain-9", order.id)
    assert bus.state.ack_waits[CONSUMER] == 90  # three heartbeats
    assert bus.fetch(CONSUMER, "cliponomicon.jobs.>") == []  # acked


@pytest.mark.db
@pytest.mark.parametrize(
    ("error", "permanent", "text"),
    [
        (OSError("disk busy"), False, "OSError: disk busy"),
        (PermanentJobError("corrupt"), True, "corrupt"),
    ],
)
def test_a_job_that_fails_reports_it_and_leaves_the_retry_to_the_orchestrator(
    session_factory, read, error, permanent, text
):
    bus = _bus()
    order = _order()
    bus.publish(DeleteClipFiles.subject(), order)

    def broken(_order):
        raise error

    _runner(session_factory, bus, broken).round()

    [(kind, envelope)] = _results(read)
    assert kind == "worker.job.failed"
    assert envelope["data"] == {
        "job_id": order.id,
        "job_type": "media.files.delete",
        "error": text,
        "permanent": permanent,
    }
    assert bus.fetch(CONSUMER, "cliponomicon.jobs.>") == []


@pytest.mark.db
def test_unknown_orders_and_invalid_data_fail_for_good_without_running(
    session_factory, read
):
    bus, done = _bus(), []
    bus.publish(
        "cliponomicon.jobs.nobody.knows",
        Envelope(
            source="t", type="nobody.knows", dataversion=1, correlationid="c", data={}
        ),
    )
    bus.publish(
        DeleteClipFiles.subject(),
        Envelope(
            source="t",
            type="media.files.delete",
            dataversion=1,
            correlationid="c",
            data={"clip_id": "no"},
        ),
    )
    runner = _runner(session_factory, bus, done.append)

    runner.round()
    runner.round()

    assert done == []
    assert [
        (kind, envelope["data"]["permanent"]) for kind, envelope in _results(read)
    ] == [
        ("worker.job.failed", True),
        ("worker.job.failed", True),
    ]


@pytest.mark.db
def test_a_redelivered_job_that_already_reported_is_only_acked(session_factory, read):
    bus, done = _bus(), []
    order = _order()
    runner = _runner(session_factory, bus, done.append)
    bus.publish(DeleteClipFiles.subject(), order)
    runner.round()
    bus.publish(
        DeleteClipFiles.subject(), order.model_copy(update={})
    )  # e.g. the ack was lost

    runner.round()

    assert len(done) == 1 and len(_results(read)) == 1


@pytest.mark.db
def test_a_long_job_says_it_is_still_running(session_factory):
    bus = _bus()
    bus.publish(DeleteClipFiles.subject(), _order())

    _runner(
        session_factory, bus, lambda _order: time.sleep(0.35), heartbeat=0.1
    ).round()

    assert len(bus.state.heartbeats) >= 2


@pytest.mark.db
def test_a_long_job_also_tells_the_orchestrator_now_and_then(session_factory, read):
    bus = _bus()
    bus.publish(DeleteClipFiles.subject(), _order())
    runner = JobRunner(
        session_factory, bus, [JobRoute(DeleteClipFiles, lambda _order: time.sleep(0.55))], SqlAlchemyUnitOfWork,
        lambda: 0.1, alive_seconds=lambda: 0.2,
    )

    runner.round()

    types = [message_type for message_type, _ in _results(read)]
    assert 2 <= types.count("worker.job.running") <= 3  # every 0.2 s, not on every bus heartbeat
    assert types[-1] == "worker.job.succeeded"
    [alive, *_] = [envelope for message_type, envelope in _results(read) if message_type == "worker.job.running"]
    assert alive["data"]["job_type"] == "media.files.delete" and alive["correlationid"] == "chain-9"


@pytest.mark.unit
def test_deleting_clip_files_removes_them_and_a_repeat_is_harmless():
    storage, clip = FakeVideoStorage(), uuid4()
    handler = DeleteClipFilesHandler(storage)

    handler.execute(DeleteClipFiles(clip_id=clip))
    handler.execute(DeleteClipFiles(clip_id=clip))

    assert storage.deleted_all == [clip, clip]


@pytest.mark.unit
def test_the_instance_routes_each_order_to_its_module():
    from app.bootstrap.messaging import job_routes

    assert [route.order.job_type for route in job_routes()] == [
        "access.clip_rules.delete",
        "access.links.purge",
        "access.user.merge",
        "accounts.sessions.purge",
        "accounts.user.delete_merged",
        "backups.destination.check",
        "backups.database.run",
        "backups.videos.run",
        "backups.copies.delete",
        "clippers.profile.refresh",
        "clippers.profiles.rebuild",
        "clippers.user.merge",
        "discovery.carousel.select",
        "interactions.user.merge",
        "media.files.delete",
        "media.clip.process",
        "media.thumbnail.extract",
        "media.thumbnail.normalize",
        "notifications.discord.clip_ready",
        "notifications.discord.carousel",
        "orchestration.flows.purge",
        "videos.clips.reassign",
    ]


@pytest.mark.unit
def test_the_discord_probe_command_is_registered() -> None:
    from app.bootstrap.cli import build_parser

    args = build_parser().parse_args(["discord-probe", "00000000-0000-0000-0000-000000000001", "--dry-run"])
    assert (args.handler.__name__, args.dry_run, args.carousel) == ("_discord_probe_command", True, False)


@pytest.mark.unit
def test_the_jobs_command_is_registered() -> None:
    from app.bootstrap.cli import build_parser

    assert (
        build_parser().parse_args(["worker", "jobs"]).handler.__name__
        == "run_jobs_command"
    )


@pytest.mark.db
def test_deleting_a_clip_removes_its_files_through_the_flow(session_factory, owner):
    """The pilot end to end: delete → outbox → relay → orchestrator → order → runner → result → flow completed.

    The flow has three steps: media removes the files, access forgets the rules of the clip (B-068) and clippers
    recounts the owner (B-073).
    """
    from app.modules.access.application.rules import DeleteClipRules as ForgetClipRules
    from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
    from app.modules.access.public import DeleteClipRules
    from app.modules.clippers.public import RefreshClipperProfile

    def forget_rules(order):
        with session_factory() as session:
            ForgetClipRules(SqlAlchemyAccessRuleRepository(session), SqlAlchemyUnitOfWork(session)).execute(order.clip_id)

    refreshed = []
    bus, storage = _bus(), FakeVideoStorage()
    with session_factory() as session:
        video = _upload(session, UUID(owner.id))
        DeleteVideo(
            SqlAlchemyVideoRepository(session), SqlAlchemyUnitOfWork(session)
        ).execute(video.id, Actor(id=UUID(owner.id), role=Role.USER))
    relay = OutboxRelay(
        session_factory, bus, FakeDistributedLock(), lambda: RelayConfig()
    )
    from app.modules.orchestration.flows.clip_deletion import CLIP_DELETION

    orchestrator = OrchestratorService(
        session_factory,
        bus,
        FakeDistributedLock(),
        lambda session: build_orchestrator(session, [CLIP_DELETION]),  # the upload's processing flow is tested apart
        SqlAlchemyUnitOfWork,
    )
    runner = JobRunner(
        session_factory,
        bus,
        [JobRoute(DeleteClipFiles, DeleteClipFilesHandler(storage).execute), JobRoute(DeleteClipRules, forget_rules),
         JobRoute(RefreshClipperProfile, refreshed.append)],
        SqlAlchemyUnitOfWork,
        lambda: 30,
    )

    relay.publish_pending()  # clip created and deleted
    orchestrator.round()  # starts the flow, writes the order
    relay.publish_pending()
    assert storage.deleted_all == []
    runner.round()  # deletes the files, writes the result
    relay.publish_pending()
    orchestrator.round()  # sends the second step
    relay.publish_pending()
    runner.round()  # forgets the access rules
    relay.publish_pending()
    orchestrator.round()  # sends the third step
    relay.publish_pending()
    runner.round()  # recounts the owner's clipper profile
    relay.publish_pending()
    orchestrator.round()  # completes the flow

    assert storage.deleted_all == [video.id]
    with session_factory() as session:
        [flow] = session.scalars(select(FlowModel).where(FlowModel.flow_type == "videos.clip.deletion")).all()
        assert (flow.flow_type, flow.status, flow.context) == (
            "videos.clip.deletion",
            FlowStatus.COMPLETED.value,
            {"clip_id": str(video.id), "owner_id": owner.id},
        )
        assert [order.user_id for order in refreshed] == [UUID(owner.id)]
        chain = [
            (row.message_type, row.envelope["correlationid"])
            for row in session.scalars(
                select(OutboxMessageModel).order_by(OutboxMessageModel.sequence)
            )
            if row.envelope["correlationid"] == flow.correlation_id
        ]
        assert chain == [
            ("videos.clip.deleted", flow.correlation_id),
            ("media.files.delete", flow.correlation_id),
            ("worker.job.succeeded", flow.correlation_id),
            ("access.clip_rules.delete", flow.correlation_id),
            ("worker.job.succeeded", flow.correlation_id),
            ("clippers.profile.refresh", flow.correlation_id),
            ("worker.job.succeeded", flow.correlation_id),
        ]


@pytest.mark.db
def test_a_job_cut_short_by_a_shutdown_goes_back_to_the_queue_without_a_result(session_factory, read):
    from app.shared.domain.workers import JobAborted

    bus = _bus()
    bus.publish(DeleteClipFiles.subject(), _order())

    def cut_short(_order):
        raise JobAborted()

    with pytest.raises(JobAborted):
        _runner(session_factory, bus, cut_short).round()

    assert _results(read) == []
    [again] = bus.fetch(CONSUMER, "cliponomicon.jobs.>")  # another runner gets it
    assert again.envelope.type == "media.files.delete"


@pytest.mark.db
def test_the_consumer_hands_out_no_more_jobs_than_the_crew_can_take(session_factory):
    bus = _bus()
    runner = JobRunner(
        session_factory, bus, [JobRoute(DeleteClipFiles, lambda _o: None)], SqlAlchemyUnitOfWork, lambda: 30,
        max_in_flight=lambda: 3,
    )

    runner.round()

    assert bus.state.max_ack_pending[CONSUMER] == 3


@pytest.mark.db
def test_worker_events_go_to_the_outbox_on_their_own(session_factory, read):
    from app.bootstrap.workers import worker_event_announcer
    from app.shared.domain.workers import WorkerScaled

    worker_event_announcer(session_factory)(
        WorkerScaled(node="n1", processes_before=1, processes_after=2, reason="backlog")
    )

    [row] = read(select(OutboxMessageModel))
    assert (row.module, row.subject) == ("worker", "cliponomicon.events.worker.scaled")
    assert row.envelope["data"] == {"node": "n1", "processes_before": 1, "processes_after": 2, "reason": "backlog"}
    assert row.envelope["source"] == "cliponomicon/worker"
