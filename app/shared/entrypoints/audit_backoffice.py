"""Backoffice screen «Auditoría»: what admins did, read only (Mateu view, step 1.3c-4)."""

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

from app.shared.domain.actor import Role
from app.shared.domain.audit import AuditFilters, AuditRecord
from app.shared.entrypoints.backoffice import backoffice_actor

AUDIT_ROUTE = "audit"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]

ENTITY_LABELS = {"user": "Usuario", "video": "Vídeo", "queue_job": "Job", "queue": "Cola"}
RESULT_LABELS = {"success": "Correcto", "failed": "Fallido"}


def _open_audit_trail():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.shared.wiring import open_audit_trail

    return open_audit_trail()


class EntityChoice(Enum):
    USER = "user"
    VIDEO = "video"
    QUEUE_JOB = "queue_job"
    QUEUE = "queue"

    def __str__(self) -> str:
        return ENTITY_LABELS[self.value]


class ResultChoice(Enum):
    SUCCESS = "success"
    FAILED = "failed"

    def __str__(self) -> str:
        return RESULT_LABELS[self.value]


@dataclass
class AuditRow:
    id: str = ""
    created: Annotated[str, Label("Fecha")] = ""
    actor: Annotated[str, Label("Quién")] = ""
    action: Annotated[str, Label("Acción")] = ""
    entity: Annotated[str, Label("Sobre")] = ""
    result: Annotated[str, Label("Resultado")] = ""


@dataclass
class AuditFiltersForm:
    action: Annotated[str, Label("Acción")] = ""
    entity_type: Annotated[EntityChoice | None, Label("Tipo")] = None
    result: Annotated[ResultChoice | None, Label("Resultado")] = None


@title("Entrada de auditoría")
@dataclass
class AuditDetail:
    created: Annotated[str, Label("Fecha")] = ""
    actor: Annotated[str, Label("Quién")] = ""
    actor_id: Annotated[str, Label("Id de quién")] = ""
    action: Annotated[str, Label("Acción")] = ""
    entity_type: Annotated[str, Label("Tipo")] = ""
    entity_id: Annotated[str, Label("Id")] = ""
    result: Annotated[str, Label("Resultado")] = ""
    metadata: Annotated[str, Label("Detalles")] = ""


def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _entity(entity_type: str) -> str:
    return ENTITY_LABELS.get(entity_type, entity_type)


def _row(record: AuditRecord) -> AuditRow:
    return AuditRow(
        id=record.id,
        created=_when(record.created_at),
        actor=record.actor_name,
        action=record.action,
        entity=f"{_entity(record.entity_type)} {record.entity_id}",
        result=RESULT_LABELS.get(record.result, record.result),
    )


def _detail(record: AuditRecord) -> AuditDetail:
    return AuditDetail(
        created=_when(record.created_at),
        actor=record.actor_name,
        actor_id=record.actor_id,
        action=record.action,
        entity_type=_entity(record.entity_type),
        entity_id=record.entity_id,
        result=RESULT_LABELS.get(record.result, record.result),
        metadata=json.dumps(record.metadata, ensure_ascii=False, indent=2, sort_keys=True) if record.metadata else "",
    )


@ui(AUDIT_ROUTE)
@title("Auditoría")
@eyes_only(roles=ADMIN_ROLES)
class AuditListing(Listing[AuditRow], Searchable, Filterable[AuditFiltersForm], Navigable[AuditDetail, str]):
    """Every audited action, newest first; nobody can change or delete it from here."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        """One page straight from the database (the log only grows)."""
        form = self.filters(request)
        entity_type = getattr(form, "entity_type", None)
        result = getattr(form, "result", None)
        filters = AuditFilters(
            search=(request.search_text or "").strip() or None,
            action=(getattr(form, "action", "") or "").strip() or None,
            entity_type=EntityChoice(entity_type).value if entity_type else None,
            result=ResultChoice(result).value if result else None,
        )
        pageable = request.pageable
        backoffice_actor()
        with _open_audit_trail() as trail:
            page = trail.list(filters, limit=pageable.size, offset=pageable.page * pageable.size)
        return ListingData(rows=[_row(record) for record in page.items], total_elements=page.total)

    def view(self, id, http=None) -> AuditDetail:
        backoffice_actor()
        with _open_audit_trail() as trail:
            record = trail.get(str(id))
        if record is None:
            raise UserFacingException("Esa entrada ya no existe.")
        return _detail(record)
