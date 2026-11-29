"""Seen and not seen over HTTP (B-070, decision 33): recording, marking, ``?seen=`` and links."""

from datetime import timedelta

import pytest

from app.modules.access.domain.links import LinkAudience, TemporaryLink, hash_code
from app.modules.access.public import ANONYMOUS, REGISTERED, AccessRule, Action, Effect, Scope
from app.modules.accounts.wiring import get_current_user, get_optional_current_user
from app.modules.videos.wiring import get_video_repository
from app.shared.infrastructure.db.types import utc_now

CODE = "a-code-of-22-chars-xyz"


@pytest.fixture
def clips(app, video_factory, video_repository):
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    return [video_repository.add(video_factory(title=f"clip {index}")) for index in range(3)]


def _as(app, user) -> None:
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = lambda: user


def _hide(access_rules, clip) -> None:
    for subject in (ANONYMOUS, REGISTERED):
        access_rules.add(AccessRule(subject, Effect.BLOCK, Action.VIEW, Scope.clip(clip.id)))


@pytest.mark.http
def test_a_view_marks_the_clip_seen_and_shows_in_detail_and_listing(app, client, clips, user_factory, video_repository):
    me = user_factory()
    _as(app, me)

    assert client.post(f"/videos/{clips[0].id}/views", json={"origin": "carousel", "device": "tv"}).status_code == 204
    client.post(f"/videos/{clips[0].id}/views", json={"origin": "direct"})

    detail = client.get(f"/videos/{clips[0].id}").json()
    assert detail["seen"] is True and detail["seen_at"] is not None
    assert client.get(f"/videos/{clips[1].id}").json()["seen"] is False
    view = video_repository.views[(clips[0].id, me.id)]
    assert (view.view_count, view.last_origin.value, view.last_device) == (2, "direct", None)
    listing = {item["id"]: item["seen"] for item in client.get("/videos").json()["items"]}
    assert listing == {str(clips[0].id): True, str(clips[1].id): False, str(clips[2].id): False}


@pytest.mark.http
def test_the_seen_filter_lists_what_i_have_seen_or_not(app, client, clips, user_factory):
    _as(app, user_factory())
    client.put(f"/videos/{clips[1].id}/seen")

    assert [item["id"] for item in client.get("/videos?seen=true").json()["items"]] == [str(clips[1].id)]
    unseen = client.get("/videos?seen=false").json()
    assert unseen["total"] == 2 and str(clips[1].id) not in {item["id"] for item in unseen["items"]}

    assert client.delete(f"/videos/{clips[1].id}/seen").status_code == 204
    assert client.get("/videos?seen=true").json()["total"] == 0


@pytest.mark.http
def test_anonymous_views_record_nothing_and_seen_needs_a_session(app, client, clips, video_repository):
    _as(app, None)

    assert client.post(f"/videos/{clips[0].id}/views", json={"origin": "external"}).status_code == 204
    assert video_repository.views == {}
    assert client.get(f"/videos/{clips[0].id}").json()["seen"] is None
    assert client.get("/videos?seen=false").status_code == 401
    assert client.put(f"/videos/{clips[0].id}/seen").status_code == 401
    assert client.post("/videos/seen", json={"all": True}).status_code == 401


@pytest.mark.http
def test_views_follow_the_acl_and_bad_input_is_refused(app, client, clips, access_rules, user_factory):
    _hide(access_rules, clips[0])
    _as(app, user_factory())

    assert client.post(f"/videos/{clips[0].id}/views", json={"origin": "direct"}).status_code == 403
    assert client.put(f"/videos/{clips[0].id}/seen").status_code == 403
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/videos/{missing}/views", json={"origin": "direct"}).status_code == 404
    assert client.post(f"/videos/{clips[1].id}/views", json={"origin": "tiktok"}).status_code == 422
    assert client.post(f"/videos/{clips[1].id}/views", json={"origin": "direct", "device": "x" * 51}).status_code == 422


@pytest.mark.http
def test_marking_many_skips_what_i_cannot_see(app, client, clips, access_rules, user_factory, video_repository):
    me = user_factory()
    _hide(access_rules, clips[0])
    _as(app, me)
    missing = "00000000-0000-0000-0000-000000000000"

    picked = client.post("/videos/seen", json={"video_ids": [str(clips[0].id), str(clips[1].id), missing]})
    assert picked.json() == {"marked": 1, "skipped": 2}

    everything = client.post("/videos/seen", json={"all": True})
    assert everything.json() == {"marked": 2, "skipped": 0}
    assert {key[0] for key in video_repository.views} == {clips[1].id, clips[2].id}
    for body in ({}, {"all": True, "video_ids": []}):
        assert client.post("/videos/seen", json=body).status_code == 422


@pytest.mark.http
def test_a_view_through_a_link_counts_with_origin_link(app, client, clips, access_rules, temporary_links, user_factory, video_repository):
    _hide(access_rules, clips[0])
    now = utc_now()
    temporary_links.add(
        TemporaryLink(
            clip_id=clips[0].id, code_hash=hash_code(CODE), code_prefix=CODE[:6], audience=LinkAudience.ANYONE,
            actions=frozenset({Action.VIEW}), expires_at=now + timedelta(days=1), created_by=clips[0].owner_id,
            created_at=now,
        )
    )
    me = user_factory()
    _as(app, me)

    assert client.post(f"/links/{CODE}/views", json={"device": "phone"}).status_code == 204
    view = video_repository.views[(clips[0].id, me.id)]
    assert (view.last_origin.value, view.last_device) == ("link", "phone")
    assert client.get(f"/links/{CODE}").json()["seen"] is True

    for code in ("not-a-code-at-all-0000", "x" * 500):
        response = client.post(f"/links/{code}/views", json={})
        assert (response.status_code, response.json()) == (404, {"detail": "Link not found"})
    _as(app, None)
    assert client.post(f"/links/{CODE}/views", json={}).status_code == 204
