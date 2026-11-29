"""Managing the temporary links of a clip through the API (B-069)."""

from uuid import uuid4

import pytest

from app.modules.access.wiring import AccessSettings
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.wiring import get_current_user
from app.modules.videos.wiring import get_video_repository

VIEW_FOR_ANYONE = {"audience": "anyone", "actions": ["view"]}


@pytest.fixture
def clip(app, user_factory, video_factory, video_repository):
    owner = user_factory()
    video = video_repository.add(video_factory(owner_id=owner.id))
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    return owner, video


def _as(app, user) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


def _links_url(video, link_id=None) -> str:
    return f"/videos/{video.id}/links" + (f"/{link_id}" if link_id else "")


@pytest.mark.http
def test_the_owner_creates_lists_and_revokes_a_link(app, client, clip, temporary_links, audit_log) -> None:
    owner, video = clip
    _as(app, owner)

    created = client.post(
        _links_url(video), json={"audience": "registered", "actions": ["download", "view"], "expires_in_hours": 2}
    )

    assert created.status_code == 201
    body = created.json()
    assert len(body["code"]) == 22 and body["code_prefix"] == body["code"][:6]
    assert (body["video_id"], body["audience"], body["actions"], body["status"], body["uses"]) == (
        str(video.id), "registered", ["view", "download"], "active", 0
    )
    listed = client.get(_links_url(video)).json()
    assert [item["id"] for item in listed] == [body["id"]] and listed[0]["code"] is None  # shown once
    assert client.delete(_links_url(video, body["id"])).status_code == 204
    after = client.get(_links_url(video)).json()[0]
    assert after["status"] == "revoked" and after["revoked_at"] is not None
    assert audit_log.entries == []  # its own clip: not audited


@pytest.mark.http
def test_an_admin_handles_the_links_of_any_clip_and_is_audited(app, client, clip, user_factory, audit_log) -> None:
    _, video = clip
    _as(app, user_factory(role=UserRole.ADMIN))

    link_id = client.post(_links_url(video), json=VIEW_FOR_ANYONE).json()["id"]
    assert client.delete(_links_url(video, link_id)).status_code == 204

    assert [entry.action for entry in audit_log.entries] == ["access.link.create", "access.link.revoke"]


@pytest.mark.http
def test_without_a_session_401_and_someone_else_403(app, client, clip, user_factory, temporary_links) -> None:
    _, video = clip

    assert client.post(_links_url(video), json=VIEW_FOR_ANYONE).status_code == 401
    assert client.get("/me/links").status_code == 401
    _as(app, user_factory())
    assert client.post(_links_url(video), json=VIEW_FOR_ANYONE).status_code == 403
    assert client.get(_links_url(video)).status_code == 403
    assert temporary_links.links == {}


@pytest.mark.http
def test_unknown_clip_or_link_404(app, client, clip) -> None:
    owner, video = clip
    _as(app, owner)

    assert client.post(f"/videos/{uuid4()}/links", json=VIEW_FOR_ANYONE).status_code == 404
    assert client.delete(_links_url(video, uuid4())).status_code == 404


@pytest.mark.http
@pytest.mark.parametrize(
    "payload",
    [
        {"audience": "anyone", "actions": ["download"]},  # without view
        {"audience": "anyone", "actions": []},
        {"audience": "anyone", "actions": ["view", "view"]},
        {"audience": "everyone", "actions": ["view"]},
        {"audience": "anyone", "actions": ["view"], "expires_in_hours": 0},
        {"audience": "anyone", "actions": ["view"], "expires_in_hours": 30 * 24 + 1},  # over the maximum
    ],
)
def test_invalid_links_are_refused_with_422(app, client, clip, payload, temporary_links) -> None:
    owner, video = clip
    _as(app, owner)

    assert client.post(_links_url(video), json=payload).status_code == 422
    assert temporary_links.links == {}


@pytest.mark.http
def test_the_maximum_comes_from_the_settings(app, client, clip, configure) -> None:
    owner, video = clip
    _as(app, owner)
    configure(AccessSettings, link_max_days=1)

    too_long = client.post(_links_url(video), json=VIEW_FOR_ANYONE)  # the default (7 days) is over it: 1 day

    assert too_long.status_code == 201
    assert client.post(_links_url(video), json=VIEW_FOR_ANYONE | {"expires_in_hours": 25}).json()["detail"] == (
        "expires_in_hours must be between 1 and 24"
    )


@pytest.mark.http
def test_my_links_are_paged_and_only_mine(app, client, clip, user_factory) -> None:
    owner, video = clip
    _as(app, owner)
    ids = [client.post(_links_url(video), json=VIEW_FOR_ANYONE).json()["id"] for _ in range(3)]
    _as(app, user_factory(role=UserRole.ADMIN))
    client.post(_links_url(video), json=VIEW_FOR_ANYONE)
    _as(app, owner)

    page = client.get("/me/links", params={"limit": 2, "offset": 0}).json()

    assert (page["total"], page["limit"], page["offset"], len(page["items"])) == (3, 2, 0, 2)
    assert {item["id"] for item in page["items"]} <= set(ids)
    assert all(item["code"] is None for item in page["items"])
