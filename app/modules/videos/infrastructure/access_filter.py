"""The ACL's «can view» as a SQL condition on ``videos`` (decision 27b, B-068)."""

from sqlalchemy import and_, false, not_, or_, true
from sqlalchemy.sql.elements import ColumnElement

from app.modules.access.public import Scope, ScopeType, ViewFilter
from app.modules.videos.infrastructure.models import (
    VideoCategoryAssignmentModel,
    VideoModel,
    VideoTagAssignmentModel,
)


def _ids(values) -> list[str]:
    return sorted(str(value) for value in values)


def _in_any(scopes: frozenset[Scope]) -> ColumnElement[bool]:
    """The clip has one of these categories or tags."""
    categories = _ids(scope.id for scope in scopes if scope.type == ScopeType.CATEGORY)
    tags = _ids(scope.id for scope in scopes if scope.type == ScopeType.TAG)
    parts = []
    if categories:
        parts.append(VideoModel.category_assignments.any(VideoCategoryAssignmentModel.category_id.in_(categories)))
    if tags:
        parts.append(VideoModel.tag_assignments.any(VideoTagAssignmentModel.tag_id.in_(tags)))
    return or_(*parts) if parts else false()


def access_condition(access: ViewFilter) -> ColumnElement[bool]:
    """The clips ``access`` lets through.

    Why it exists:
        The listing applies the ACL in its own query, so the page and the total
        are right (decision 27b). This is ``ViewFilter.admits`` written in SQL,
        and must stay equal to it: ``tests/db/test_video_access_listing.py``
        compares the two on the same rules.
    """
    if access.everything:
        return true()
    catalog = and_(
        not_(_in_any(access.named_blocked)),
        or_(
            _in_any(access.named_allowed),
            and_(not_(_in_any(access.group_blocked)), or_(_in_any(access.group_allowed), true() if access.instance_allows else false())),
        ),
    )
    visible = [catalog]
    if access.blocked_clips:
        visible = [and_(VideoModel.id.not_in(_ids(access.blocked_clips)), catalog)]
    if access.allowed_clips:
        visible.append(VideoModel.id.in_(_ids(access.allowed_clips)))
    if access.owner_id is not None:
        visible.append(VideoModel.owner_id == str(access.owner_id))
    return or_(*visible)
