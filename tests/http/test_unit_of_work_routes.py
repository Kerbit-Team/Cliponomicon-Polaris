from uuid import uuid4

import pytest

from app.modules.accounts.wiring import get_current_user
from app.modules.catalog.wiring import get_video_tag_repository
from app.modules.videos.wiring import get_video_repository


@pytest.mark.http
def test_route_commits_once_after_a_write(
    app, client, user_factory, video_tag_repository, unit_of_work
) -> None:
    user = user_factory()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_video_tag_repository] = lambda: video_tag_repository

    response = client.post("/tags", json={"name": "speedrun"})

    assert response.status_code == 201
    assert unit_of_work.commits == 1


@pytest.mark.http
def test_rejected_use_case_does_not_commit(
    app, client, user_factory, video_repository, unit_of_work
) -> None:
    user = user_factory()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_video_repository] = lambda: video_repository

    response = client.post(f"/interactions/videos/{uuid4()}/favorite")

    assert response.status_code == 404
    assert unit_of_work.commits == 0
