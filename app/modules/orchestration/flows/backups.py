"""Backups (B-080, decision 38): the daily copy of the database, the weekly copy of videos, checking a destination
and deleting copies by hand."""

from app.modules.backups.public import (
    CheckDestination,
    CopiesDeletionRequested,
    DeleteCopies,
    DestinationSaved,
    RunDatabaseBackup,
    RunVideoBackup,
)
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

# Copies marked «Borrando» in the backoffice: only the worker sees their files.
COPIES_DELETE = FlowDefinition(
    name="backups.copies.delete",
    trigger=CopiesDeletionRequested,
    context=lambda data: {"copy_ids": data["copy_ids"]},
    steps=(StepDefinition("delete", lambda context, attempt: DeleteCopies(copy_ids=context["copy_ids"])),),
)
