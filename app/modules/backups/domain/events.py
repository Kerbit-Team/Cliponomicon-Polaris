"""Events backups emits (catalogue in `docs/notes/events.md`)."""

from uuid import UUID

from app.shared.domain.events import DomainEvent


class DestinationSaved(DomainEvent):
    """A destination was created or its folder changed: the worker checks it can write there (B-080)."""

    event_type = "backups.destination.saved"
    module = "backups"

    destination_id: UUID


class CopiesDeletionRequested(DomainEvent):
    """Copies were marked «Borrando» from the backoffice: the worker removes their files, then their rows (B-080)."""

    event_type = "backups.copies.deletion_requested"
    module = "backups"

    copy_ids: list[UUID]
