"""The backoffice home: an operations panel built from several modules (step 1.3c-4).

It lives in bootstrap because it joins accounts, videos and media, which must not
know about each other; each module only gives its own figures.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

from mateu_ui.uidl import Label, Section, button, eyes_only, read_only, title, ui

from app.modules.accounts.application.overview import AccountsOverview, get_accounts_overview
from app.modules.accounts.domain.ports import UserRepository
from app.modules.media.public import QueueSummary, VideoProcessingStatus
from app.modules.videos.application.list_videos import ListVideos, ListVideosQuery
from app.modules.videos.domain.video import Video
from app.shared.domain.actor import Actor, Role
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


def _load_overview(actor: Actor) -> InstanceOverview:
    # Imported here so the view can be registered without a database or Redis.
    from app.modules.accounts.wiring import open_accounts_services
    from app.modules.media.wiring import open_media_operations
    from app.modules.videos.wiring import open_videos_services

    with open_accounts_services() as accounts, open_videos_services() as videos, open_media_operations() as media:
        return gather_overview(actor, accounts.user_repository, videos.list_videos, media.queue_summary.execute)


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

    @button("Refrescar")
    def refresh(self):
        self._load()
        return self
