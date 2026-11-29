"""Clipper profiles (B-073): recount one owner when their clip or a clip rule changes; everyone otherwise."""

from app.modules.access.public import RulesChanged, ScopeType
from app.modules.clippers.public import RebuildClipperProfiles, RefreshClipperProfile
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.orchestration.domain.schedules import MissedRun, ScheduleDefinition
from app.modules.videos.public import ClipUpdated


def _one_owner(data):
    if "scope_type" in data:  # access.rules.changed: only a clip rule has a single owner
        owner = data.get("clip_owner_id") if data["scope_type"] == ScopeType.CLIP.value else None
        return {"user_id": owner} if owner else None
    return {"user_id": data["owner_id"]}


def _everyone(data):
    return {} if data.get("scope_type") != ScopeType.CLIP.value else None


CLIPPER_REFRESH = FlowDefinition(
    name="clippers.profile.refresh",
    trigger=(ClipUpdated, RulesChanged),
    context=_one_owner,
    # Not one at a time: a recount is cheap, and one running could have read the clips before this change.
    steps=(StepDefinition("refresh", lambda context, attempt: RefreshClipperProfile(user_id=context["user_id"])),),
)

CLIPPER_REBUILD = FlowDefinition(
    name="clippers.profiles.rebuild",
    trigger=RulesChanged,
    context=_everyone,
    # One at a time (plan answer): a change during a rebuild is caught by the nightly one.
    one_running_per_context=True,
    steps=(StepDefinition("rebuild", lambda context, attempt: RebuildClipperProfiles()),),
)

CLIPPER_REBUILD_SCHEDULE = ScheduleDefinition(
    name="clippers.profiles.rebuild",
    title="Reconstrucción de los perfiles de clipeador",
    flow=CLIPPER_REBUILD.name,
    cron="45 3 * * *",
    missed=MissedRun.RUN_ON_START,
)
