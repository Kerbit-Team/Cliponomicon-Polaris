"""The backoffice home: an operations panel built from several modules (step 1.3c-4).

It lives in bootstrap because it joins accounts, videos and media, which must not
know about each other; each module only gives its own figures.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Annotated
from uuid import UUID

from mateu_ui.uidl import Dashboard, Label, Panel, action, button, eyes_only, title, ui
from mateu_ui.uidl.components import Component, MetricCard, MetricTrend, Text
from mateu_ui.uidl.listing import PageResult
from mateu_ui.uidl.more_components import Grid, GridColumn

from app.modules.accounts.application.overview import AccountsOverview, get_accounts_overview
from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.public import UserName, UserNames
from app.modules.accounts.entrypoints.backoffice import USERS_ROUTE
from app.modules.orchestration.entrypoints.backoffice import DEAD_FLOWS_ROUTE, FLOWS_ROUTE
from app.modules.videos.entrypoints.backoffice import VIDEOS_ROUTE
from app.modules.videos.public import VideoProcessingStatus
from app.modules.orchestration.domain.model import FlowStatus
from app.modules.videos.application.list_videos import ListVideos, ListVideosQuery
from app.modules.videos.application.storage_use import ReadStorageUse, StorageUse
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor, Role
from app.shared.domain.workers import NodeState, WorkerNode
from app.shared.entrypoints.backoffice import backoffice_actor, size_text
from config.settings import APP_VERSION

RECENT_FAILURES = 5


@dataclass(frozen=True)
class InstanceOverview:
    accounts: AccountsOverview
    clips: dict[VideoProcessingStatus, int]
    recent_failures: list[Video]
    storage: StorageUse
    owners: dict[UUID, UserName] = field(default_factory=dict)  # of those clips


def gather_overview(
    actor: Actor,
    user_repository: UserRepository,
    list_videos: ListVideos,
    user_names: UserNames,
    storage_use: ReadStorageUse,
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
        recent_failures=list(failures),
        storage=storage_use.execute(),
        owners=user_names.read({video.owner_id for video in failures}),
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
    # Imported here so the view can be registered without a database.
    from app.modules.accounts.wiring import open_accounts_services
    from app.modules.videos.wiring import open_videos_services

    with open_accounts_services() as accounts, open_videos_services() as videos:
        return gather_overview(actor, accounts.user_repository, videos.list_videos, videos.users, videos.storage_use)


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


def _failed_row(video: Video, owners: dict[UUID, UserName]) -> FailedClipRow:
    return FailedClipRow(
        title=video.title,
        owner=owners[video.owner_id].username if video.owner_id in owners else str(video.owner_id),
        uploaded=video.created_at.strftime("%Y-%m-%d %H:%M") if video.created_at else "",
    )


# Where each card leads (B-138): the screen where its figure is dealt with.
CARD_ROUTES = {
    "openVideos": f"/{VIDEOS_ROUTE}",
    "openFailedVideos": f"/{VIDEOS_ROUTE}?status=FAILED",  # the listing reads its filters from the URL
    "openFlows": f"/{FLOWS_ROUTE}",
    "openDeadFlows": f"/{DEAD_FLOWS_ROUTE}",
    "openUsers": f"/{USERS_ROUTE}",
}
# A card whose figure means something is wrong shows a red «▼ Revisar» (the renderer ignores a card's style).
ALERT_LABEL = "Revisar"


def _card(title: str, value: object, action_id: str | None = None, alert: bool = False, description: str | None = None):
    return MetricCard(
        title=title,
        value=str(value),
        action_id=action_id,
        description=description,
        trend=MetricTrend.down if alert else None,
        trend_label=ALERT_LABEL if alert else None,
    )


def _storage_card(storage: StorageUse) -> MetricCard:
    """What the clips take and, below, what is left on their disk and the clips missing from the figure (B-077)."""
    notes = ["No se puede leer el disco" if storage.free_bytes is None else f"Quedan {size_text(storage.free_bytes)}"]
    if storage.unmeasured_clips:
        notes.append(f"{storage.unmeasured_clips} sin medir")
    return _card("Espacio ocupado", size_text(storage.used_bytes), "openVideos", description=" · ".join(notes))


def build_cards(
    overview: InstanceOverview, messaging: MessagingOverview, workers: list[WorkerNodeRow]
) -> dict[str, MetricCard]:
    """The figures of the panel as cards, keyed by the view field that holds each one.

    Why it exists:
        Which figure counts as a problem is the point of the panel: failed
        clips, dead flows, a NATS that does not answer, a fallen worker or no
        super admin are drawn in the error colour so they stand out.
    """
    clips = overview.clips
    running = sum(1 for row in workers if row.state == NODE_STATES[NodeState.RUNNING])
    fallen = any(row.state == NODE_STATES[NodeState.DOWN] for row in workers)
    nats_down = messaging.queued_jobs is None
    accounts = overview.accounts
    return {
        "ready": _card("Clips listos", clips[VideoProcessingStatus.READY], "openVideos"),
        "pending": _card("Pendientes", clips[VideoProcessingStatus.PENDING], "openVideos"),
        "processing": _card("Procesando", clips[VideoProcessingStatus.PROCESSING], "openVideos"),
        "failed": _card(
            "Fallidos", clips[VideoProcessingStatus.FAILED], "openFailedVideos",
            alert=clips[VideoProcessingStatus.FAILED] > 0,
        ),
        "storage": _storage_card(overview.storage),
        "running_flows": _card("Flujos en curso", messaging.running_flows, "openFlows"),
        "dead_flows": _card("Flujos muertos", messaging.dead_flows, "openDeadFlows", alert=messaging.dead_flows > 0),
        "unpublished": _card("Mensajes sin publicar", messaging.unpublished, description="Outbox"),
        "queued_orders": _card(
            "Trabajos en cola", "NATS no responde" if nats_down else messaging.queued_jobs,
            description="Flujo JOBS", alert=nats_down,
        ),
        "workers": _card(
            "Workers activos", f"{running} de {len(workers)}", alert=fallen or not workers,
        ),
        "users": _card(
            "Usuarios", accounts.total_users, "openUsers", alert=not accounts.has_super_admin,
            description=f"{accounts.active_users} activos" + ("" if accounts.has_super_admin else " · sin super admin"),
        ),
    }


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


def _grid(row_type: type, rows: list) -> Grid:
    """A read-only table of dataclass rows, with the column titles of their ``Label`` markers."""
    columns = []
    for f in fields(row_type):
        label = next(m.value for m in f.type.__metadata__ if isinstance(m, Label))
        columns.append(GridColumn(id=_camel(f.name), label=label))
    content = [{_camel(f.name): getattr(row, f.name) for f in fields(row_type)} for row in rows]
    return Grid(content=tuple(columns), page=PageResult(content=content, total_elements=len(rows)), compact=True)


def _empty(text: str) -> Text:
    return Text(text=text)


@ui("status")
@title("Estado de la instancia")
@eyes_only(roles=[Role.ADMIN.value, Role.SUPER_ADMIN.value])
class InstanceStatus(Dashboard):
    """The backoffice home: a band of cards and, below, the workers, the failures and the instance."""

    ready: MetricCard | None = None
    pending: MetricCard | None = None
    processing: MetricCard | None = None
    failed: MetricCard | None = None
    storage: MetricCard | None = None
    running_flows: MetricCard | None = None
    dead_flows: MetricCard | None = None
    unpublished: MetricCard | None = None
    queued_orders: MetricCard | None = None
    workers: MetricCard | None = None
    users: MetricCard | None = None
    worker_nodes: Annotated[Component | None, Panel("Workers", col_span=3)] = None
    recent_failures: Annotated[Component | None, Panel("Últimos clips fallidos", col_span=2)] = None
    instance: Annotated[Component | None, Panel("Instancia")] = None

    def __init__(self) -> None:
        # Mateu builds a new view on every request, so the data is always fresh.
        self._load()

    def _load(self) -> None:
        overview = _load_overview(backoffice_actor())
        messaging = _load_messaging()
        workers = _load_workers()
        for name, card in build_cards(overview, messaging, workers).items():
            setattr(self, name, card)
        self.worker_nodes = _grid(WorkerNodeRow, workers) if workers else _empty("Ningún worker ha dado señales.")
        failures = [_failed_row(video, overview.owners) for video in overview.recent_failures]
        self.recent_failures = _grid(FailedClipRow, failures) if failures else _empty("Ningún clip ha fallado.")
        self.instance = Text(text=f"Versión {APP_VERSION}")

    @button("Refrescar")
    def refresh(self):
        self._load()
        return self

    @action()
    def open_videos(self) -> str:
        return CARD_ROUTES["openVideos"]

    @action()
    def open_failed_videos(self) -> str:
        return CARD_ROUTES["openFailedVideos"]

    @action()
    def open_flows(self) -> str:
        return CARD_ROUTES["openFlows"]

    @action()
    def open_dead_flows(self) -> str:
        return CARD_ROUTES["openDeadFlows"]

    @action()
    def open_users(self) -> str:
        return CARD_ROUTES["openUsers"]
