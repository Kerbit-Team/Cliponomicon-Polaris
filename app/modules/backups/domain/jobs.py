"""Orders backups runs in the worker (catalogue in `docs/notes/events.md`)."""

from uuid import UUID

from app.shared.domain.jobs import JobOrder


class CheckDestination(JobOrder):
    """Try to write in a destination folder and keep the result (B-080): only the worker sees the folder."""

    job_type = "backups.destination.check"
    module = "backups"

    destination_id: UUID


class RunDatabaseBackup(JobOrder):
    """Dump the database to its destination, record the copy and drop those past the maximum (B-080)."""

    job_type = "backups.database.run"
    module = "backups"


class RunVideoBackup(JobOrder):
    """Copy the clip files (full or incremental) with a paired database dump, and drop the old chain (B-080)."""

    job_type = "backups.videos.run"
    module = "backups"
