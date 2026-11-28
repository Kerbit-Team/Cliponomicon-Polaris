"""Backoffice screen of media: worker events (Mateu view, step 1.3c-3; the queue screen left with RQ in the 1.8b)."""

import json
from dataclasses import dataclass
from enum import Enum
from typing import Annotated

from mateu_ui.uidl import (
    Filterable,
    Label,
    Listing,
    ListingData,
    Navigable,
    Searchable,
    SearchRequest,
    UserFacingException,
    eyes_only,
    title,
    ui,
)

from app.modules.media.public import (
    WorkerEvent,
    WorkerEventFilters,
    WorkerEventNotFoundError,
)
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor

WORKER_EVENTS_ROUTE = "worker-events"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]


def _open_media_operations():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.media.wiring import open_media_operations

    return open_media_operations()


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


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
