"""Backups (B-080, decision 38): the daily copy of the database, the weekly copy of videos, and checking a destination."""

from app.modules.backups.public import CheckDestination, DestinationSaved, RunDatabaseBackup, RunVideoBackup
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.schedules import MissedRun, ScheduleDefinition

DATABASE_BACKUP = FlowDefinition(
    name="backups.database",
    steps=(StepDefinition("dump", lambda context, attempt: RunDatabaseBackup()),),
)

DATABASE_BACKUP_SCHEDULE = ScheduleDefinition(
    name="backups.database",
    title="Copia de seguridad de la base de datos",
    flow=DATABASE_BACKUP.name,
    cron="30 3 * * *",
    missed=MissedRun.RUN_ON_START,
)

VIDEO_BACKUP = FlowDefinition(
    name="backups.videos",
    steps=(StepDefinition("copy", lambda context, attempt: RunVideoBackup()),),
)

VIDEO_BACKUP_SCHEDULE = ScheduleDefinition(
    name="backups.videos",
    title="Copia de seguridad de los vídeos",
    flow=VIDEO_BACKUP.name,
    cron="30 4 * * 0",
    missed=MissedRun.RUN_ON_START,
)

# Only the worker sees the destination folders, so it checks a new one.
DESTINATION_CHECK = FlowDefinition(
    name="backups.destination.check",
    trigger=DestinationSaved,
    context=lambda data: {"destination_id": data["destination_id"]},
    steps=(
        StepDefinition(
            "check", lambda context, attempt: CheckDestination(destination_id=context["destination_id"])
        ),
    ),
)
