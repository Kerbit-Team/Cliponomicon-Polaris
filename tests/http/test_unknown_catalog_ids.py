"""Uploading or editing a clip with categories or tags that do not exist (B-004, B-106): 422 with those ids."""

from uuid import uuid4

import pytest

from app.modules.accounts.wiring import get_current_user
from app.modules.media.wiring import get_video_storage
from app.modules.videos.wiring import get_video_repository


@pytest.fixture
def owner(app, user_factory, video_repository, video_storage):
    user = user_factory(username="alice")
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_video_storage] = lambda: video_storage
    app.dependency_overrides[get_current_user] = lambda: user
    return user


@pytest.mark.http
def test_an_upload_naming_unknown_ids_is_rejected_before_storing_anything(
    client, owner, catalog_references, video_repository, video_storage
):
    known, missing_category, missing_tag = uuid4(), uuid4(), uuid4()
    catalog_references.missing = {missing_category, missing_tag}

    response = client.post(
        "/videos",
        data={
            "title": "Boss clip",
            "category_ids": [str(known), str(missing_category), str(missing_category)],
            "tag_ids": [str(missing_tag)],
        },
        files={"file": ("clip.mp4", b"video-bytes", "video/mp4")},
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Unknown categories or tags",
        "category_ids": [str(missing_category)],
        "tag_ids": [str(missing_tag)],
    }
    assert video_storage.saved == [] and video_repository.created == []


@pytest.mark.http
def test_an_edit_naming_unknown_ids_changes_nothing(client, owner, catalog_references, video_repository, video_factory):
    video = video_repository.add(video_factory(owner_id=owner.id, owner_username="alice"))
    missing = uuid4()
    catalog_references.missing = {missing}

    response = client.patch(f"/videos/{video.id}", json={"tag_ids": [str(missing)]})

    assert response.status_code == 422
    assert response.json()["tag_ids"] == [str(missing)] and response.json()["category_ids"] == []
    assert video_repository.updated == []
