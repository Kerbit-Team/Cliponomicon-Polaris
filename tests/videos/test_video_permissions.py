from uuid import uuid4

import pytest

from app.modules.accounts.domain.user import UserRole
from app.modules.videos.domain.video import (
    Video,
    VideoOwner,
    can_delete_video,
    can_edit_video,
)
from app.modules.media.domain.media import VideoProcessingStatus
from tests.factories import utc_now


def make_video(*, owner_id=None) -> Video:
    now = utc_now()
    resolved_owner_id = owner_id or uuid4()
    return Video(
        id=uuid4(),
        owner_id=resolved_owner_id,
        owner=VideoOwner(
            id=resolved_owner_id,
            username="owner",
            display_name=None,
        ),
        title="Clip",
        description="Context",
        original_filename="clip.mp4",
        edited=False,
        edited_at=None,
        processing_status=VideoProcessingStatus.PENDING,
        width=None,
        height=None,
        aspect_ratio=None,
        duration_seconds=None,
        source_created_at=None,
        thumbnail_path=None,
        variants=[],
        latest_processing_error=None,
        favorite_count=0,
        categories=[],
        tags=[],
        created_at=now,
        updated_at=now,
    )


# Viewing, reacting and favorites follow the ACL: tests/access and the HTTP tests of each route.


@pytest.mark.unit
def test_owner_admin_and_super_admin_can_edit_video(user_factory) -> None:
    owner = user_factory(role=UserRole.USER)
    admin = user_factory(role=UserRole.ADMIN)
    super_admin = user_factory(role=UserRole.SUPER_ADMIN)
    stranger = user_factory(role=UserRole.USER)
    video = make_video(owner_id=owner.id)

    assert can_edit_video(video, owner) is True
    assert can_edit_video(video, admin) is True
    assert can_edit_video(video, super_admin) is True
    assert can_edit_video(video, stranger) is False
    assert can_edit_video(video, None) is False


@pytest.mark.unit
def test_owner_and_super_admin_can_delete_video(user_factory) -> None:
    owner = user_factory(role=UserRole.USER)
    admin = user_factory(role=UserRole.ADMIN)
    super_admin = user_factory(role=UserRole.SUPER_ADMIN)
    video = make_video(owner_id=owner.id)

    assert can_delete_video(video, owner) is True
    assert can_delete_video(video, super_admin) is True
    assert can_delete_video(video, admin) is False
    assert can_delete_video(video, None) is False
