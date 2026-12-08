"""Every flow and scheduled task of the instance, declared in code. A new one goes into FLOWS or SCHEDULES.

Flows may only use the ``public.py`` of other modules (their events and orders).
"""

from app.modules.orchestration.domain.flows import FlowDefinition
from app.modules.orchestration.domain.schedules import ScheduleDefinition
from app.modules.orchestration.flows.backups import (
    COPIES_DELETE,
    DATABASE_BACKUP,
    DATABASE_BACKUP_SCHEDULE,
    DESTINATION_CHECK,
    VIDEO_BACKUP,
    VIDEO_BACKUP_SCHEDULE,
)
from app.modules.orchestration.flows.carousel import CAROUSEL_DAILY, CAROUSEL_DAILY_SCHEDULE
from app.modules.orchestration.flows.carousel_notice import CAROUSEL_NOTICE
from app.modules.orchestration.flows.clip_deletion import CLIP_DELETION
from app.modules.orchestration.flows.clippers import CLIPPER_REBUILD, CLIPPER_REBUILD_SCHEDULE, CLIPPER_REFRESH
from app.modules.orchestration.flows.thumbnail_change import THUMBNAIL_CHANGE
from app.modules.orchestration.flows.clip_processing import CLIP_PROCESSING
from app.modules.orchestration.flows.flow_purge import FLOW_PURGE, FLOW_PURGE_SCHEDULE
from app.modules.orchestration.flows.link_purge import LINK_PURGE, LINK_PURGE_SCHEDULE
from app.modules.orchestration.flows.session_purge import SESSION_PURGE, SESSION_PURGE_SCHEDULE
from app.modules.orchestration.flows.user_merge import USER_MERGE

FLOWS: tuple[FlowDefinition, ...] = (
    CLIP_DELETION, CLIP_PROCESSING, THUMBNAIL_CHANGE, FLOW_PURGE, SESSION_PURGE, LINK_PURGE,
    CLIPPER_REFRESH, CLIPPER_REBUILD, CAROUSEL_DAILY, CAROUSEL_NOTICE, USER_MERGE, DATABASE_BACKUP, DESTINATION_CHECK,
    VIDEO_BACKUP, COPIES_DELETE,
)

SCHEDULES: tuple[ScheduleDefinition, ...] = (
    FLOW_PURGE_SCHEDULE, SESSION_PURGE_SCHEDULE, LINK_PURGE_SCHEDULE, CLIPPER_REBUILD_SCHEDULE, CAROUSEL_DAILY_SCHEDULE,
    DATABASE_BACKUP_SCHEDULE, VIDEO_BACKUP_SCHEDULE,
)
