"""Managing backup destinations (B-080, decision 38a): only a super admin, audited."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.modules.backups.domain.events import DestinationSaved
from app.modules.backups.domain.model import (
    BackupKind,
    BackupPermissionError,
    Destination,
    DestinationInUseError,
    DestinationNotFoundError,
    InvalidDestinationError,
    validate_destination,
)
from app.modules.backups.domain.ports import BackupStorage, BackupStorageError, DestinationRepository
from app.shared.domain.actor import Actor, Role
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.messaging import Outbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class ManageDestinations:
    def __init__(
        self, destinations: DestinationRepository, unit_of_work: UnitOfWork, audit_log: AuditLog, outbox: Outbox
    ) -> None:
        self.destinations = destinations
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log
        self.outbox = outbox

    def list(self, actor: Actor) -> list[Destination]:
        _require_super_admin(actor)
        return sorted(self.destinations.list(), key=lambda destination: destination.name.lower())

    def save(
        self,
        actor: Actor,
        name: str,
        folder: str,
        for_database: bool,
        for_videos: bool,
        destination_id: UUID | None = None,
    ) -> Destination:
        """Create a destination, or change one when ``destination_id`` is given.

        Why it exists:
            Each kind of copy has one destination at most, so marking this one
            for a kind takes the mark from the other (answer of 2026-12-01). A
            new folder is checked by the worker, the only process that sees it:
            ``DestinationSaved`` goes to the outbox with the change.

        Raises:
            BackupPermissionError: the actor is not a super admin.
            InvalidDestinationError: empty name, a folder that is not absolute, or a name in use.
            DestinationNotFoundError: ``destination_id`` does not exist.
        """
        _require_super_admin(actor)
        name, folder = validate_destination(name, folder)
        same_name = self.destinations.get_by_name(name)
        if same_name is not None and same_name.id != destination_id:
            raise InvalidDestinationError("A destination with that name already exists")
        if destination_id is None:
            destination = Destination(name=name, folder=folder, for_database=for_database, for_videos=for_videos)
            before = None
        else:
            current = self.destinations.get(destination_id)
            if current is None:
                raise DestinationNotFoundError(str(destination_id))
            before = replace(current)
            destination = replace(current, name=name, folder=folder, for_database=for_database, for_videos=for_videos)
            if folder != current.folder:
                destination.checked_at, destination.check_error = None, None
        for kind, wanted in ((BackupKind.DATABASE, for_database), (BackupKind.VIDEOS, for_videos)):
            other = self.destinations.for_kind(kind) if wanted else None
            if other is not None and other.id != destination.id:
                self.destinations.save(
                    replace(other, for_database=False) if kind == BackupKind.DATABASE else replace(other, for_videos=False)
                )
        self.destinations.save(destination)
        if before is None or before.folder != destination.folder:
            self.outbox.add(DestinationSaved(destination_id=destination.id))
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.name or "",
                action="backups.destination.save",
                entity_type="backup_destination",
                entity_id=str(destination.id),
                metadata={"before": _describe(before), "after": _describe(destination)},
            )
        )
        self.unit_of_work.commit()
        return destination

    def delete(self, actor: Actor, destination_id: UUID) -> None:
        """Delete a destination that no kind of copy uses; its copies stay in the record with their paths.

        Raises:
            BackupPermissionError, DestinationNotFoundError, DestinationInUseError.
        """
        _require_super_admin(actor)
        destination = self.destinations.get(destination_id)
        if destination is None:
            raise DestinationNotFoundError(str(destination_id))
        if destination.for_database or destination.for_videos:
            raise DestinationInUseError(destination.name)
        self.destinations.remove(destination_id)
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.name or "",
                action="backups.destination.delete",
                entity_type="backup_destination",
                entity_id=str(destination_id),
                metadata={"before": _describe(destination)},
            )
        )
        self.unit_of_work.commit()


class CheckDestinationFolder:
    """Runs ``backups.destination.check`` in the worker, which is where the folders are mounted."""

    def __init__(
        self,
        destinations: DestinationRepository,
        storage: BackupStorage,
        unit_of_work: UnitOfWork,
        now: Callable[[], datetime],
    ) -> None:
        self.destinations = destinations
        self.storage = storage
        self.unit_of_work = unit_of_work
        self.now = now

    def execute(self, destination_id: UUID) -> Destination | None:
        """Try to write in the folder and keep the result; a destination deleted meanwhile is skipped."""
        destination = self.destinations.get(destination_id)
        if destination is None:
            return None
        try:
            self.storage.check_writable(destination.folder)
            destination.check_error = None
        except BackupStorageError as error:
            destination.check_error = str(error)[:255]
        destination.checked_at = self.now()
        self.destinations.save(destination)
        self.unit_of_work.commit()
        logger.info(
            "Backup destination checked destination_id=%s ok=%s", destination.id, destination.check_error is None
        )
        return destination


def _require_super_admin(actor: Actor) -> None:
    if actor.role != Role.SUPER_ADMIN:
        raise BackupPermissionError("Only a super admin manages backups")


def _describe(destination: Destination | None) -> dict | None:
    if destination is None:
        return None
    return {
        "name": destination.name,
        "folder": destination.folder,
        "for_database": destination.for_database,
        "for_videos": destination.for_videos,
    }
