"""The access rules of a clip through the API (B-068, phase C)."""

from uuid import uuid4

import pytest

from app.modules.access.public import ANONYMOUS, AccessRule, Action, Effect, Scope
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.wiring import get_current_user
from app.modules.videos.wiring import get_video_repository

BLOCK_ANONYMOUS = {"subject": "anonymous", "effect": "block", "action": "view"}


@pytest.fixture
def clip(app, user_factory, video_factory, video_repository):
    owner = user_factory()
    video = video_repository.add(video_factory(owner_id=owner.id))
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    return owner, video


def _as(app, user) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


def _rules_url(video, rule_id=None) -> str:
    return f"/videos/{video.id}/access-rules" + (f"/{rule_id}" if rule_id else "")


@pytest.mark.http
def test_the_owner_adds_lists_and_removes_the_rules_of_its_clip(app, client, clip, access_rules, audit_log) -> None:
    owner, video = clip
    _as(app, owner)

    created = client.post(_rules_url(video), json=BLOCK_ANONYMOUS)
    listed = client.get(_rules_url(video))

    assert created.status_code == 201
    body = created.json()
    assert (body["subject"], body["user_id"], body["effect"], body["action"], body["created_by"]) == (
        "anonymous", None, "block", "view", str(owner.id)
    )
    assert [rule["id"] for rule in listed.json()] == [body["id"]]
    assert client.delete(_rules_url(video, body["id"])).status_code == 204
    assert client.get(_rules_url(video)).json() == [] and access_rules.rules == {}
    assert audit_log.entries == []  # its own clip: not audited


@pytest.mark.http
def test_an_admin_manages_the_rules_of_any_clip_and_is_audited(app, client, clip, user_factory, audit_log) -> None:
    _, video = clip
    _as(app, user_factory(role=UserRole.ADMIN))

    rule_id = client.post(_rules_url(video), json=BLOCK_ANONYMOUS).json()["id"]
    assert client.delete(_rules_url(video, rule_id)).status_code == 204

    assert [entry.action for entry in audit_log.entries] == ["access.rule.create", "access.rule.delete"]


@pytest.mark.http
def test_another_user_may_not_see_or_change_the_rules(app, client, clip, user_factory, access_rules) -> None:
    _, video = clip
    rule = access_rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(video.id)))
    _as(app, user_factory())

    assert client.get(_rules_url(video)).status_code == 403
    assert client.post(_rules_url(video), json=BLOCK_ANONYMOUS).status_code == 403
    assert client.delete(_rules_url(video, rule.id)).status_code == 403
    assert list(access_rules.rules) == [rule.id]


@pytest.mark.http
def test_an_anonymous_visitor_must_sign_in(client, clip) -> None:
    _, video = clip

    assert client.get(_rules_url(video)).status_code == 401
    assert client.post(_rules_url(video), json=BLOCK_ANONYMOUS).status_code == 401


@pytest.mark.http
def test_the_errors_of_a_rule(app, client, clip, video_factory, video_repository, access_rules, known_users) -> None:
    owner, video = clip
    own_other = video_repository.add(video_factory(owner_id=owner.id))
    foreign = access_rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(own_other.id)))
    known_users.known = {owner.id}
    _as(app, owner)

    assert client.post(_rules_url(video), json=BLOCK_ANONYMOUS).status_code == 201
    assert client.post(_rules_url(video), json={**BLOCK_ANONYMOUS, "effect": "allow"}).status_code == 409
    stranger = {"subject": "user", "user_id": str(uuid4()), "effect": "allow", "action": "view"}
    assert client.post(_rules_url(video), json=stranger).status_code == 422
    assert client.post(_rules_url(video), json={"subject": "user", "effect": "allow", "action": "view"}).status_code == 422
    assert client.delete(_rules_url(video, foreign.id)).status_code == 404  # a rule of another clip
    assert client.delete(_rules_url(video, uuid4())).status_code == 404
    assert client.get(f"/videos/{uuid4()}/access-rules").status_code == 404
