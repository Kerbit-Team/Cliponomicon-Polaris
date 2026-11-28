"""Every night, forget sessions closed long ago (step 1.9c, B-067)."""

from app.modules.accounts.public import PurgeSessions
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.schedules import MissedRun, ScheduleDefinition

SESSION_PURGE = FlowDefinition(
    name="accounts.sessions.purge",
    steps=(StepDefinition("purge", lambda context, attempt: PurgeSessions()),),
)

SESSION_PURGE_SCHEDULE = ScheduleDefinition(
    name="accounts.sessions.purge",
    title="Purga de sesiones cerradas",
    flow=SESSION_PURGE.name,
    cron="45 3 * * *",
    missed=MissedRun.RUN_ON_START,
)
