"""Every night, forget old flows (decision 19, step 1.6c): the first scheduled task."""

from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.jobs import PurgeFlows
from app.modules.orchestration.domain.schedules import MissedRun, ScheduleDefinition

FLOW_PURGE = FlowDefinition(
    name="orchestration.flows.purge",
    steps=(StepDefinition("purge", lambda context, attempt: PurgeFlows()),),
)

FLOW_PURGE_SCHEDULE = ScheduleDefinition(
    name="orchestration.flows.purge",
    title="Purga de flujos antiguos",
    flow=FLOW_PURGE.name,
    cron="30 3 * * *",
    missed=MissedRun.RUN_ON_START,
)
