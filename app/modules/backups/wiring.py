"""Assembles backups: the backoffice services and the orders the worker runs (B-080)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.modules.backups.application.copies import ManageCopies, RemoveCopies
from app.modules.backups.application.database import BackupDatabase, DatabaseBackupPolicy
from app.modules.backups.application.destinations import CheckDestinationFolder, ManageDestinations
from app.modules.backups.application.restore import BackupRecord, KeepBackupRecord, PrepareRestore, RestoreVideos
from app.modules.backups.application.videos import BackupVideos, VideoBackupPolicy, VideoSources
from app.modules.backups.domain.jobs import CheckDestination, DeleteCopies, RunDatabaseBackup, RunVideoBackup
from app.modules.backups.domain.model import BackupCopy, BackupKind
from app.modules.backups.domain.ports import DatabaseBackupTool
from app.modules.backups.infrastructure.local_storage import LocalBackupStorage
from app.modules.backups.infrastructure.mysql_dump import MariadbDumpTool, MysqlDumpTool
from app.modules.backups.infrastructure.postgres_dump import PostgresDumpTool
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
from app.shared.wiring import UnsupportedDatabaseError, get_distributed_lock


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


def _dump_tool(database_url: str | None = None) -> DatabaseBackupTool:
    """The dump program of the engine in ``DATABASE_URL``.

    Raises:
        UnsupportedDatabaseError: the engine has none (SQLite, only for tests).
    """
    from config.settings import settings

    url = database_url or settings.database_url
    tools = {"mysql": MysqlDumpTool, "mariadb": MariadbDumpTool, "postgresql": PostgresDumpTool}
    backend = make_url(url).get_backend_name()
    if backend not in tools:
        raise UnsupportedDatabaseError(f"No dump program for the '{backend}' database")
    return tools[backend](url)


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


@dataclass(frozen=True)
class RestoreServices:
    """What ``app restore`` (app.bootstrap) needs from backups."""

    prepare: PrepareRestore
    videos: RestoreVideos
    tool: DatabaseBackupTool
    video_root: str
    video_folders: tuple[str, ...]


def restore_services() -> RestoreServices:
    sources, storage, tool = _video_sources(), LocalBackupStorage(), _dump_tool()
    return RestoreServices(
        prepare=PrepareRestore(storage, sources.folders, tool),
        videos=RestoreVideos(storage),
        tool=tool,
        video_root=sources.root,
        video_folders=sources.folders,
    )


def instance_name() -> str:
    return read_settings(BackupSettings).instance_name


def database_destination_name(session_factory: Callable[[], Session] | None = None) -> str | None:
    with (session_factory or SessionLocal)() as session:
        destination = SqlAlchemyDestinationRepository(session).for_kind(BackupKind.DATABASE)
        return destination.name if destination is not None else None


def recorded_checksum(path: str, session_factory: Callable[[], Session] | None = None) -> str | None:
    """The SHA-256 the record keeps for a database copy at ``path``, or None if the record does not have it."""
    with (session_factory or SessionLocal)() as session:
        copies = SqlAlchemyBackupCopyRepository(session).of_kind(BackupKind.DATABASE)
        return next((copy.checksum for copy in copies if copy.path == path), None)


def _keep_record(session: Session) -> KeepBackupRecord:
    return KeepBackupRecord(
        SqlAlchemyDestinationRepository(session), SqlAlchemyBackupCopyRepository(session), SqlAlchemyUnitOfWork(session)
    )


def read_backup_record(session_factory: Callable[[], Session] | None = None) -> BackupRecord:
    with (session_factory or SessionLocal)() as session:
        return _keep_record(session).read()


def put_back_backup_record(record: BackupRecord | None, plan, session_factory: Callable[[], Session] | None = None) -> None:
    """After loading a dump: the record read before (or, without one, the restored copy closed as completed)."""
    with (session_factory or SessionLocal)() as session:
        _keep_record(session).put_back(record, plan, utc_now())


def backup_current_database(session_factory: Callable[[], Session] | None = None) -> BackupCopy | None:
    """A database copy that deletes no old one: ``app restore`` makes it before loading another."""
    with (session_factory or SessionLocal)() as session:
        return BackupDatabase(
            SqlAlchemyDestinationRepository(session),
            SqlAlchemyBackupCopyRepository(session),
            _dump_tool(),
            LocalBackupStorage(),
            SqlAlchemyUnitOfWork(session),
            get_distributed_lock(),
            _database_policy,
            utc_now,
        ).execute(prune=False)


# The orders backups runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(CheckDestination, _check_destination),
    JobRoute(RunDatabaseBackup, _run_database_backup),
    JobRoute(RunVideoBackup, _run_video_backup),
    JobRoute(DeleteCopies, _delete_copies),
)
