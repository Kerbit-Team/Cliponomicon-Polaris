"""Backoffice screens of media: processing queue and worker events (Mateu views, step 1.3c-3)."""

import json
from dataclasses import dataclass
from enum import Enum
from typing import Annotated

from mateu_ui.uidl import (
    Deletable,
    Filterable,
    Label,
    Listing,
    ListingData,
    Message,
    Navigable,
    Searchable,
    SearchRequest,
    UserFacingException,
    eyes_only,
    list_toolbar_button,
    title,
    ui,
)

from app.modules.media.public import (
    QueueJob,
    QueueJobNotFoundError,
    WorkerEvent,
    WorkerEventFilters,
    WorkerEventNotFoundError,
)
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor, require_super_admin

QUEUE_ROUTE = "queue"
WORKER_EVENTS_ROUTE = "worker-events"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]


def _open_media_operations():
    # Imported here so this module can be imported (and its views registered) without a database or Redis.
    from app.modules.media.wiring import open_media_operations

    return open_media_operations()


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


# ---------------------------------------------------------------- queue


class JobStatusChoice(Enum):
    QUEUED = "queued"
    STARTED = "started"
    FAILED = "failed"

    def __str__(self) -> str:
        return {"queued": "En cola", "started": "En curso", "failed": "Fallido"}[self.value]


@dataclass
class QueueJobRow:
    id: Annotated[str, Label("Job")] = ""
    video: Annotated[str, Label("Vídeo")] = ""
    status: Annotated[str, Label("Estado")] = ""
    attempts: Annotated[int, Label("Intentos")] = 0
    enqueued: Annotated[str, Label("En cola desde")] = ""


@dataclass
class QueueFilters:
    status: Annotated[JobStatusChoice | None, Label("Estado")] = None


def _job_row(job: QueueJob) -> QueueJobRow:
    return QueueJobRow(
        id=job.id,
        video=job.video_id,
        status=str(JobStatusChoice(job.status)),
        attempts=job.attempts,
        enqueued=_when(job.enqueued_at),
    )


@ui(QUEUE_ROUTE)
@title("Cola de procesado")
@eyes_only(roles=ADMIN_ROLES)
class QueueListing(Listing[QueueJobRow], Filterable[QueueFilters], Deletable[str]):
    """The jobs RQ holds now; acting on them is for super admins (as in the API)."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        """Few jobs at a time, so they are read whole and paged in memory."""
        status = getattr(self.filters(request), "status", None)
        backoffice_actor()
        with _open_media_operations() as services:
            jobs = services.list_queue_jobs.execute(JobStatusChoice(status).value if status else None)
        return ListingData.of([_job_row(job) for job in jobs])

    @list_toolbar_button("Reencolar", confirmation_required=True)
    def requeue(self, rows: list[QueueJobRow]):
        """Requeue the selected jobs; one that cannot be requeued does not stop the others."""
        actor = backoffice_actor()
        require_super_admin(actor, "reencolar trabajos")
        done, problems = 0, []
        with _open_media_operations() as services:
            for row in rows:
                try:
                    services.requeue_queue_job.execute(row.id, actor)
                    done += 1
                except QueueJobNotFoundError:
                    problems.append(row.id)
        if problems:
            raise UserFacingException(
                f"Reencolados: {done}. No se pudieron reencolar (ya no existen o no dicen qué vídeo procesan): "
                + ", ".join(problems)
                + "."
            )
        return Message(f"Reencolados: {done}.")

    @list_toolbar_button("Vaciar fallidos", confirmation_required=True, rows_selected_required=False)
    def clear_failed(self):
        actor = backoffice_actor()
        require_super_admin(actor, "vaciar los trabajos fallidos")
        with _open_media_operations() as services:
            deleted = services.clear_failed_jobs.execute(actor)
        return Message(f"Trabajos fallidos borrados: {deleted}.")

    def delete_all_by_id(self, selected_ids: list, http=None) -> None:
        actor = backoffice_actor()
        require_super_admin(actor, "borrar trabajos")
        with _open_media_operations() as services:
            for job_id in selected_ids:
                try:
                    services.delete_queue_job.execute(str(job_id), actor)
                except QueueJobNotFoundError:
                    continue


# ---------------------------------------------------------------- worker events


class LevelChoice(Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"

    def __str__(self) -> str:
        return {"info": "Info", "warning": "Aviso", "error": "Error"}[self.value]


@dataclass
class WorkerEventRow:
    id: str = ""
    created: Annotated[str, Label("Fecha")] = ""
    level: Annotated[str, Label("Nivel")] = ""
    event_type: Annotated[str, Label("Tipo")] = ""
    message: Annotated[str, Label("Mensaje")] = ""
    video: Annotated[str, Label("Vídeo")] = ""
    job: Annotated[str, Label("Job")] = ""


@dataclass
class WorkerEventFiltersForm:
    level: Annotated[LevelChoice | None, Label("Nivel")] = None
    event_type: Annotated[str, Label("Tipo")] = ""


@title("Evento del worker")
@dataclass
class WorkerEventDetail:
    created: Annotated[str, Label("Fecha")] = ""
    level: Annotated[str, Label("Nivel")] = ""
    event_type: Annotated[str, Label("Tipo")] = ""
    worker: Annotated[str, Label("Worker")] = ""
    video: Annotated[str, Label("Vídeo")] = ""
    job: Annotated[str, Label("Job")] = ""
    message: Annotated[str, Label("Mensaje")] = ""
    metadata: Annotated[str, Label("Metadatos")] = ""


def _level(value: str) -> str:
    try:
        return str(LevelChoice(value))
    except ValueError:
        return value


def _event_row(event: WorkerEvent) -> WorkerEventRow:
    return WorkerEventRow(
        id=event.id,
        created=_when(event.created_at),
        level=_level(event.level),
        event_type=event.event_type,
        message=event.message,
        video=str(event.video_id or ""),
        job=event.job_id or "",
    )


def _event_detail(event: WorkerEvent) -> WorkerEventDetail:
    return WorkerEventDetail(
        created=_when(event.created_at),
        level=_level(event.level),
        event_type=event.event_type,
        worker=event.worker_name,
        video=str(event.video_id or ""),
        job=event.job_id or "",
        message=event.message,
        metadata=json.dumps(event.metadata, ensure_ascii=False, indent=2, sort_keys=True) if event.metadata else "",
    )


@ui(WORKER_EVENTS_ROUTE)
@title("Eventos del worker")
@eyes_only(roles=ADMIN_ROLES)
class WorkerEventsListing(
    Listing[WorkerEventRow],
    Searchable,
    Filterable[WorkerEventFiltersForm],
    Navigable[WorkerEventDetail, str],
):
    """What the worker reported while processing, newest first (read only)."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        """One page straight from the database (the table grows with every clip)."""
        form = self.filters(request)
        level = getattr(form, "level", None)
        filters = WorkerEventFilters(
            level=LevelChoice(level).value if level else None,
            event_type=(getattr(form, "event_type", "") or "").strip() or None,
            search=(request.search_text or "").strip() or None,
        )
        pageable = request.pageable
        backoffice_actor()
        with _open_media_operations() as services:
            page = services.list_worker_events.execute(
                filters, limit=pageable.size, offset=pageable.page * pageable.size
            )
        return ListingData(rows=[_event_row(event) for event in page.items], total_elements=page.total)

    def view(self, id, http=None) -> WorkerEventDetail:
        backoffice_actor()
        with _open_media_operations() as services:
            try:
                event = services.get_worker_event.execute(str(id))
            except WorkerEventNotFoundError:
                raise UserFacingException("Ese evento ya no existe.") from None
        return _event_detail(event)
