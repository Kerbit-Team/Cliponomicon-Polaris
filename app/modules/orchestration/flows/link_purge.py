"""Every night, forget temporary links revoked or expired long ago (B-069)."""

from app.modules.access.public import PurgeLinks
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.schedules import MissedRun, ScheduleDefinition

LINK_PURGE = FlowDefinition(
    name="access.links.purge",
    steps=(StepDefinition("purge", lambda context, attempt: PurgeLinks()),),
)

LINK_PURGE_SCHEDULE = ScheduleDefinition(
    name="access.links.purge",
    title="Purga de enlaces temporales caducados o revocados",
    flow=LINK_PURGE.name,
    cron="15 4 * * *",
    missed=MissedRun.RUN_ON_START,
)
