"""SQL repositories of backups."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.modules.backups.domain.model import BackupCopy, BackupKind, BackupStatus, Destination
from app.modules.backups.domain.ports import BackupCopyRepository, DestinationRepository
from app.modules.backups.infrastructure.models import BackupCopyModel, BackupDestinationModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


def _destination(model: BackupDestinationModel) -> Destination:
    return Destination(
        id=UUID(model.id),
        name=model.name,
        folder=model.folder,
        for_database=model.for_database,
        for_videos=model.for_videos,
        checked_at=model.checked_at,
        check_error=model.check_error,
    )


class SqlAlchemyDestinationRepository(DestinationRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self) -> list[Destination]:
        return [_destination(model) for model in self.session.scalars(select(BackupDestinationModel))]

    def get(self, destination_id: UUID) -> Destination | None:
        model = self.session.get(BackupDestinationModel, str(destination_id))
        return _destination(model) if model is not None else None

    def get_by_name(self, name: str) -> Destination | None:
        model = self.session.scalar(select(BackupDestinationModel).where(BackupDestinationModel.name == name))
        return _destination(model) if model is not None else None

    def for_kind(self, kind: BackupKind) -> Destination | None:
        column = BackupDestinationModel.for_database if kind == BackupKind.DATABASE else BackupDestinationModel.for_videos
        model = self.session.scalar(select(BackupDestinationModel).where(column.is_(True)).limit(1))
        return _destination(model) if model is not None else None

    def save(self, destination: Destination) -> None:
        model = self.session.get(BackupDestinationModel, str(destination.id))
        if model is None:
            model = BackupDestinationModel(id=str(destination.id))
            self.session.add(model)
        model.name = destination.name
        model.folder = destination.folder
        model.for_database = destination.for_database
        model.for_videos = destination.for_videos
        model.checked_at = destination.checked_at
        model.check_error = destination.check_error
        flush_changes(self.session)

    def remove(self, destination_id: UUID) -> None:
        self.session.execute(delete(BackupDestinationModel).where(BackupDestinationModel.id == str(destination_id)))
        flush_changes(self.session)


def _copy(model: BackupCopyModel) -> BackupCopy:
    return BackupCopy(
        id=UUID(model.id),
        kind=BackupKind(model.kind),
        destination_id=UUID(model.destination_id),
        destination_name=model.destination_name,
        path=model.path,
        status=BackupStatus(model.status),
        started_at=model.started_at,
        finished_at=model.finished_at,
        size_bytes=model.size_bytes,
        checksum=model.checksum,
        error=model.error,
        paired_id=UUID(model.paired_id) if model.paired_id else None,
        chain_id=UUID(model.chain_id) if model.chain_id else None,
    )


class SqlAlchemyBackupCopyRepository(BackupCopyRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def of_kind(self, kind: BackupKind) -> list[BackupCopy]:
        query = select(BackupCopyModel).where(BackupCopyModel.kind == kind.value).order_by(BackupCopyModel.started_at)
        return [_copy(model) for model in self.session.scalars(query)]

    def save(self, copy: BackupCopy) -> None:
        model = self.session.get(BackupCopyModel, str(copy.id))
        if model is None:
            model = BackupCopyModel(id=str(copy.id))
            self.session.add(model)
        model.kind = copy.kind.value
        model.destination_id = str(copy.destination_id)
        model.destination_name = copy.destination_name
        model.path = copy.path
        model.status = copy.status.value
        model.started_at = copy.started_at
        model.finished_at = copy.finished_at
        model.size_bytes = copy.size_bytes
        model.checksum = copy.checksum
        model.error = copy.error
        model.paired_id = str(copy.paired_id) if copy.paired_id else None
        model.chain_id = str(copy.chain_id) if copy.chain_id else None
        flush_changes(self.session)

    def remove(self, copy_id: UUID) -> None:
        self.session.execute(delete(BackupCopyModel).where(BackupCopyModel.id == str(copy_id)))
        flush_changes(self.session)
