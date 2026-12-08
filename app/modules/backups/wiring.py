"""Assembles backups: the backoffice services and the orders the worker runs (B-080)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.backups.application.copies import ManageCopies, RemoveCopies
from app.modules.backups.application.database import BackupDatabase, DatabaseBackupPolicy
from app.modules.backups.application.destinations import CheckDestinationFolder, ManageDestinations
from app.modules.backups.application.videos import BackupVideos, VideoBackupPolicy, VideoSources
from app.modules.backups.domain.jobs import CheckDestination, DeleteCopies, RunDatabaseBackup, RunVideoBackup
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from app.modules.backups.infrastructure.mysql_dump import MysqlDumpTool
from app.modules.backups.infrastructure.repository import (
    SqlAlchemyBackupCopyRepository,
    SqlAlchemyDestinationRepository,
)
from app.modules.backups.public import BackupSettings
from app.modules.settings.public import read_settings
from app.shared.domain.jobs import JobRoute
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.session import SessionLocal
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox
from app.shared.wiring import get_distributed_lock


@dataclass(frozen=True)
class BackupServices:
    destinations: ManageDestinations
    copies: ManageCopies


@contextmanager
def open_backup_services(session_factory: Callable[[], Session] | None = None) -> Iterator[BackupServices]:
    """The backoffice screens live outside FastAPI's ``Depends``; tests pass their own session factory."""
    with (session_factory or SessionLocal)() as session:
        unit_of_work, audit, outbox = SqlAlchemyUnitOfWork(session), SqlAlchemyAuditLog(session), SqlAlchemyOutbox(session)
        yield BackupServices(
            destinations=ManageDestinations(SqlAlchemyDestinationRepository(session), unit_of_work, audit, outbox),
            copies=ManageCopies(SqlAlchemyBackupCopyRepository(session), unit_of_work, audit, outbox),
        )


def _database_policy() -> DatabaseBackupPolicy:
    current = read_settings(BackupSettings)
    return DatabaseBackupPolicy(instance_name=current.instance_name, maximum=current.max_database_copies)


def _video_policy() -> VideoBackupPolicy:
    current = read_settings(BackupSettings)
    return VideoBackupPolicy(instance_name=current.instance_name, maximum=current.max_video_copies)


def _video_sources() -> VideoSources:
    from app.modules.media.public import VIDEO_BACKUP_FOLDERS, video_storage_root

    return VideoSources(root=video_storage_root(), folders=VIDEO_BACKUP_FOLDERS)


def _dump_tool():
    from config.settings import settings

    return MysqlDumpTool(settings.database_url)


def _check_destination(order: CheckDestination) -> None:
    with SessionLocal() as session:
        CheckDestinationFolder(
            SqlAlchemyDestinationRepository(session), LocalBackupStorage(), SqlAlchemyUnitOfWork(session), utc_now
        ).execute(order.destination_id)


def _run_database_backup(order: RunDatabaseBackup) -> None:
    with SessionLocal() as session:
        BackupDatabase(
            SqlAlchemyDestinationRepository(session),
            SqlAlchemyBackupCopyRepository(session),
            _dump_tool(),
            LocalBackupStorage(),
            SqlAlchemyUnitOfWork(session),
            get_distributed_lock(),
            _database_policy,
            utc_now,
        ).execute()


def _run_video_backup(order: RunVideoBackup) -> None:
    with SessionLocal() as session:
        BackupVideos(
            SqlAlchemyDestinationRepository(session),
            SqlAlchemyBackupCopyRepository(session),
            _dump_tool(),
            LocalBackupStorage(),
            SqlAlchemyUnitOfWork(session),
            get_distributed_lock(),
            _video_policy,
            _video_sources,
            utc_now,
        ).execute()


def _delete_copies(order: DeleteCopies) -> None:
    with SessionLocal() as session:
        RemoveCopies(
            SqlAlchemyBackupCopyRepository(session),
            LocalBackupStorage(),
            SqlAlchemyUnitOfWork(session),
            get_distributed_lock(),
        ).execute(order.copy_ids)


# The orders backups runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(CheckDestination, _check_destination),
    JobRoute(RunDatabaseBackup, _run_database_backup),
    JobRoute(RunVideoBackup, _run_video_backup),
    JobRoute(DeleteCopies, _delete_copies),
)
