"""The backoffice home: an operations panel built from several modules (step 1.3c-4).

It lives in bootstrap because it joins accounts, videos and media, which must not
know about each other; each module only gives its own figures.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated

from mateu_ui.uidl import Label, Section, button, eyes_only, read_only, title, ui

from app.modules.accounts.application.overview import AccountsOverview, get_accounts_overview
from app.modules.accounts.domain.ports import UserRepository
from app.modules.media.public import QueueSummary, VideoProcessingStatus
from app.modules.orchestration.domain.model import FlowStatus
from app.modules.videos.application.list_videos import ListVideos, ListVideosQuery
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor, Role
from app.shared.domain.workers import NodeState, WorkerNode
from app.shared.entrypoints.backoffice import backoffice_actor
from config.settings import APP_VERSION

RECENT_FAILURES = 5


@dataclass(frozen=True)
class InstanceOverview:
    accounts: AccountsOverview
    clips: dict[VideoProcessingStatus, int]
    queue: QueueSummary
    recent_failures: list[Video]


def gather_overview(
    actor: Actor,
    user_repository: UserRepository,
    list_videos: ListVideos,
    queue_summary: Callable[[], QueueSummary],
) -> InstanceOverview:
    """Collect the figures of the panel.

    Why it exists:
        Clip counts reuse the clip listing (its ``total`` with one row per
        status) instead of a query of their own, so they follow the same
        visibility rules as the «Vídeos» screen.
    """
    clips = {
        status: list_videos.execute(ListVideosQuery(processing_status=status, limit=1), actor).total
        for status in VideoProcessingStatus
    }
    failures = list_videos.execute(
        ListVideosQuery(processing_status=VideoProcessingStatus.FAILED, limit=RECENT_FAILURES), actor
    ).items
    return InstanceOverview(
        accounts=get_accounts_overview(user_repository),
        clips=clips,
        queue=queue_summary(),
        recent_failures=list(failures),
    )


@dataclass(frozen=True)
class MessagingOverview:
    running_flows: int
    dead_flows: int
    unpublished: int
    queued_jobs: int | None  # None: NATS did not answer


def gather_messaging(
    count_flows: Callable[[], dict],
    count_unpublished: Callable[[], int],
    stored_jobs: Callable[[], int],
) -> MessagingOverview:
    """Flows, outbox and job queue figures (step 1.6d); a NATS that does not answer leaves the rest visible."""
    flows = count_flows()
    try:
        queued_jobs = stored_jobs()
    except Exception:
        queued_jobs = None
    return MessagingOverview(
        running_flows=flows.get(FlowStatus.RUNNING, 0),
        dead_flows=flows.get(FlowStatus.DEAD, 0),
        unpublished=count_unpublished(),
        queued_jobs=queued_jobs,
    )


def _load_messaging() -> MessagingOverview:
    from app.modules.orchestration.wiring import open_orchestration_services
    from app.shared.domain.messaging import JOBS_STREAM
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.messaging.outbox import count_unpublished
    from app.shared.wiring import get_event_bus

    with open_orchestration_services() as orchestration, SessionLocal() as session:
        return gather_messaging(
            orchestration.count_flows.execute,
            lambda: count_unpublished(session),
            lambda: get_event_bus().stored_messages(JOBS_STREAM),
        )


def _load_overview(actor: Actor) -> InstanceOverview:
    # Imported here so the view can be registered without a database or Redis.
    from app.modules.accounts.wiring import open_accounts_services
    from app.modules.media.wiring import open_media_operations
    from app.modules.videos.wiring import open_videos_services

    with open_accounts_services() as accounts, open_videos_services() as videos, open_media_operations() as media:
        return gather_overview(actor, accounts.user_repository, videos.list_videos, media.queue_summary.execute)


@dataclass
class WorkerNodeRow:
    node: Annotated[str, Label("Worker")] = ""
    state: Annotated[str, Label("Estado")] = ""
    busy: Annotated[int, Label("Ocupados")] = 0
    processes: Annotated[int, Label("Procesos")] = 0
    max_processes: Annotated[int, Label("Máximo")] = 0
    memory: Annotated[str, Label("Memoria")] = ""
    last_seen: Annotated[str, Label("Último latido (UTC)")] = ""
    started: Annotated[str, Label("Arrancado (UTC)")] = ""


NODE_STATES = {NodeState.RUNNING: "Activo", NodeState.STOPPED: "Parado", NodeState.DOWN: "Caído"}


def worker_rows(nodes: list[WorkerNode], now: datetime, down_after_seconds: float) -> list[WorkerNodeRow]:
    """One row per supervisor; «Caído» is worked out here, from its last heartbeat."""
    return [
        WorkerNodeRow(
            node=node.node,
            state=NODE_STATES[node.state(now, down_after_seconds)],
            busy=node.busy,
            processes=node.processes,
            max_processes=node.max_processes,
            memory="—" if node.memory_percent is None else f"{node.memory_percent:.0f} %",
            last_seen=node.last_seen_at.strftime("%Y-%m-%d %H:%M:%S"),
            started=node.started_at.strftime("%Y-%m-%d %H:%M:%S"),
        )
        for node in nodes
    ]


def _load_workers() -> list[WorkerNodeRow]:
    from app.bootstrap.workers import node_down_after_seconds
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.db.types import utc_now
    from app.shared.infrastructure.workers.nodes import SqlAlchemyWorkerNodes

    with SessionLocal() as session:
        nodes = SqlAlchemyWorkerNodes(session).list()
    return worker_rows(nodes, utc_now(), node_down_after_seconds())


@dataclass
class FailedClipRow:
    title: Annotated[str, Label("Título")] = ""
    owner: Annotated[str, Label("Dueño")] = ""
    uploaded: Annotated[str, Label("Subido")] = ""


def _failed_row(video: Video) -> FailedClipRow:
    return FailedClipRow(
        title=video.title,
        owner=video.owner.username if video.owner is not None else str(video.owner_id),
        uploaded=video.created_at.strftime("%Y-%m-%d %H:%M") if video.created_at else "",
    )


@ui("status")
@title("Estado de la instancia")
@read_only
@eyes_only(roles=[Role.ADMIN.value, Role.SUPER_ADMIN.value])
class InstanceStatus:
    version: Annotated[str, Label("Versión"), Section("Instancia")] = ""
    has_super_admin: Annotated[bool, Label("Hay super admin")] = False
    total_users: Annotated[int, Label("Usuarios")] = 0
    active_users: Annotated[int, Label("Usuarios activos")] = 0
    pending: Annotated[int, Label("Pendientes"), Section("Clips")] = 0
    processing: Annotated[int, Label("Procesando")] = 0
    ready: Annotated[int, Label("Listos")] = 0
    failed: Annotated[int, Label("Fallidos")] = 0
    redis: Annotated[str, Label("Redis"), Section("Cola")] = ""
    workers: Annotated[int, Label("Workers conectados")] = 0
    queued_jobs: Annotated[int, Label("Jobs en cola")] = 0
    started_jobs: Annotated[int, Label("Jobs en curso")] = 0
    failed_jobs: Annotated[int, Label("Jobs fallidos")] = 0
    running_flows: Annotated[int, Label("Flujos en curso"), Section("Flujos y mensajería")] = 0
    dead_flows: Annotated[int, Label("Flujos muertos")] = 0
    unpublished: Annotated[int, Label("Mensajes sin publicar (outbox)")] = 0
    queued_orders: Annotated[str, Label("Trabajos pendientes en JOBS")] = ""
    worker_nodes: Annotated[list[WorkerNodeRow], Label("Workers"), Section("Workers")] = field(default_factory=list)
    recent_failures: Annotated[list[FailedClipRow], Label("Últimos clips fallidos"), Section("Fallos recientes")] = field(
        default_factory=list
    )

    def __init__(self) -> None:
        # Mateu builds a new view on every request, so the data is always fresh.
        self._load()

    def _load(self) -> None:
        overview = _load_overview(backoffice_actor())
        self.version = APP_VERSION
        self.has_super_admin = overview.accounts.has_super_admin
        self.total_users = overview.accounts.total_users
        self.active_users = overview.accounts.active_users
        self.pending = overview.clips[VideoProcessingStatus.PENDING]
        self.processing = overview.clips[VideoProcessingStatus.PROCESSING]
        self.ready = overview.clips[VideoProcessingStatus.READY]
        self.failed = overview.clips[VideoProcessingStatus.FAILED]
        queue = overview.queue
        self.redis = "Responde" if queue.reachable else f"No responde ({queue.detail})"
        self.workers = queue.workers
        self.queued_jobs = queue.queued
        self.started_jobs = queue.started
        self.failed_jobs = queue.failed
        self.recent_failures = [_failed_row(video) for video in overview.recent_failures]
        messaging = _load_messaging()
        self.running_flows = messaging.running_flows
        self.dead_flows = messaging.dead_flows
        self.unpublished = messaging.unpublished
        self.queued_orders = "NATS no responde" if messaging.queued_jobs is None else str(messaging.queued_jobs)
        self.worker_nodes = _load_workers()

    @button("Refrescar")
    def refresh(self):
        self._load()
        return self
