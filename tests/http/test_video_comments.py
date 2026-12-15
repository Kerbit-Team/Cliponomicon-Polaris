"""Comments over HTTP (B-071, decision 34): the routes, their errors, links and ``comment_count``."""

from datetime import timedelta

import pytest

from app.modules.access.domain.links import LinkAudience, TemporaryLink, hash_code
from app.modules.access.public import ANONYMOUS, REGISTERED, AccessRule, Action, Effect, Scope
from app.modules.accounts.wiring import get_current_user, get_optional_current_user
from app.modules.videos.wiring import get_video_repository
from app.shared.domain.actor import Role
from app.shared.infrastructure.db.types import utc_now

CODE = "a-code-of-22-chars-xyz"


@pytest.fixture
def clip(app, video_factory, video_repository, user_factory):
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    return video_repository.add(video_factory(owner_id=user_factory().id))


def _as(app, user) -> None:
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = lambda: user


def _block(access_rules, clip, action) -> None:
    for subject in (ANONYMOUS, REGISTERED):
        access_rules.add(AccessRule(subject, Effect.BLOCK, action, Scope.clip(clip.id)))


@pytest.mark.http
def test_comment_edit_and_read_them_in_order(app, client, clip, user_factory, comment_authors):
    me = user_factory()
    comment_authors.names[me.id] = "me"
    _as(app, me)

    posted = client.post(f"/videos/{clip.id}/comments", json={"text": "  primero  "})
    assert posted.status_code == 201
    body = posted.json()
    assert (body["text"], body["author"], body["can_edit"], body["can_delete"]) == (
        "primero", {"id": str(me.id), "username": "me"}, True, True
    )
    client.post(f"/videos/{clip.id}/comments", json={"text": "segundo"})
    edited = client.patch(f"/videos/{clip.id}/comments/{body['id']}", json={"text": "editado"})
    assert edited.status_code == 200 and edited.json()["edited_at"] is not None

    page = client.get(f"/videos/{clip.id}/comments?limit=1").json()
    assert (page["total"], page["limit"], [item["text"] for item in page["items"]]) == (2, 1, ["editado"])
    assert client.get(f"/videos/{clip.id}").json()["comment_count"] == 2
    assert client.get("/videos").json()["items"][0]["comment_count"] == 2
    client.post(f"/interactions/videos/{clip.id}/favorite")
    assert client.get("/interactions/me/video-favorites").json()["items"][0]["comment_count"] == 2


@pytest.mark.http
def test_a_deleted_comment_stays_without_text(app, client, clip, user_factory):
    _as(app, user_factory())
    comment = client.post(f"/videos/{clip.id}/comments", json={"text": "hola"}).json()

    assert client.delete(f"/videos/{clip.id}/comments/{comment['id']}").status_code == 204

    item = client.get(f"/videos/{clip.id}/comments").json()["items"][0]
    assert (item["deleted"], item["text"], item["can_edit"], item["can_delete"]) == (True, None, False, False)
    assert client.get(f"/videos/{clip.id}").json()["comment_count"] == 0


@pytest.mark.http
def test_who_may_edit_and_delete(app, client, clip, user_factory, video_repository, audit_log):
    author, stranger, admin = user_factory(), user_factory(), user_factory(role=Role.ADMIN)
    owner = user_factory(id=clip.owner_id)
    _as(app, author)
    first = client.post(f"/videos/{clip.id}/comments", json={"text": "uno"}).json()["id"]
    second = client.post(f"/videos/{clip.id}/comments", json={"text": "dos"}).json()["id"]

    _as(app, stranger)
    assert client.patch(f"/videos/{clip.id}/comments/{first}", json={"text": "x"}).status_code == 403
    assert client.delete(f"/videos/{clip.id}/comments/{first}").status_code == 403
    assert client.get(f"/videos/{clip.id}/comments").json()["items"][0]["can_delete"] is False

    _as(app, owner)
    assert client.get(f"/videos/{clip.id}/comments").json()["items"][0]["can_delete"] is True
    assert client.patch(f"/videos/{clip.id}/comments/{first}", json={"text": "x"}).status_code == 403
    assert client.delete(f"/videos/{clip.id}/comments/{first}").status_code == 204
    _as(app, admin)
    assert client.delete(f"/videos/{clip.id}/comments/{second}").status_code == 204
    assert [entry.action for entry in audit_log.entries] == ["interactions.comment.delete"]


@pytest.mark.http
def test_the_acl_decides_reading_and_writing(app, client, clip, access_rules, user_factory):
    author = user_factory()
    _as(app, author)
    comment = client.post(f"/videos/{clip.id}/comments", json={"text": "hola"}).json()["id"]

    _block(access_rules, clip, Action.INTERACT)
    assert client.get(f"/videos/{clip.id}/comments").status_code == 200
    assert client.post(f"/videos/{clip.id}/comments", json={"text": "otra"}).status_code == 403
    assert client.patch(f"/videos/{clip.id}/comments/{comment}", json={"text": "x"}).status_code == 403
    assert client.delete(f"/videos/{clip.id}/comments/{comment}").status_code == 204  # taking it back is allowed

    _block(access_rules, clip, Action.VIEW)
    assert client.get(f"/videos/{clip.id}/comments").status_code == 403


@pytest.mark.http
def test_bad_requests(app, client, clip, user_factory, configure):
    from app.modules.interactions.public import InteractionsSettings

    configure(InteractionsSettings, max_comment_length=5)
    missing = "00000000-0000-0000-0000-000000000000"
    _as(app, None)
    assert client.post(f"/videos/{clip.id}/comments", json={"text": "hola"}).status_code == 401
    assert client.get(f"/videos/{clip.id}/comments").status_code == 200  # reading needs no session

    _as(app, user_factory())
    too_long = client.post(f"/videos/{clip.id}/comments", json={"text": "seis c"})
    assert (too_long.status_code, too_long.json()["detail"]) == (422, "A comment must have between 1 and 5 characters")
    assert client.post(f"/videos/{clip.id}/comments", json={"text": "  "}).status_code == 422
    assert client.post(f"/videos/{missing}/comments", json={"text": "hola"}).status_code == 404
    assert client.patch(f"/videos/{clip.id}/comments/{missing}", json={"text": "hola"}).json() == {"detail": "Comment not found"}


@pytest.mark.http
def test_comments_through_a_link(app, client, clip, access_rules, temporary_links, user_factory):
    _block(access_rules, clip, Action.VIEW)
    now = utc_now()
    temporary_links.add(
        TemporaryLink(
            clip_id=clip.id, code_hash=hash_code(CODE), code_prefix=CODE[:6], audience=LinkAudience.ANYONE,
            actions=frozenset({Action.VIEW, Action.INTERACT}), expires_at=now + timedelta(days=1),
            created_by=clip.owner_id, created_at=now,
        )
    )
    _as(app, None)
    assert client.get(f"/links/{CODE}/comments").json()["total"] == 0
    assert client.post(f"/links/{CODE}/comments", json={"text": "hola"}).status_code == 401

    _as(app, user_factory())
    assert client.post(f"/links/{CODE}/comments", json={"text": "hola"}).status_code == 201
    assert client.get(f"/links/{CODE}/comments").json()["total"] == 1
    assert client.get(f"/links/{CODE}").json()["comment_count"] == 1
    assert client.get(f"/videos/{clip.id}/comments").status_code == 403  # the clip's own routes follow the ACL
    for code in ("not-a-code-at-all-0000", "x" * 500):
        response = client.get(f"/links/{code}/comments")
        assert (response.status_code, response.json()) == (404, {"detail": "Link not found"})


@pytest.mark.http
def test_without_interact_the_link_does_not_let_comment(app, client, clip, temporary_links, user_factory):
    now = utc_now()
    temporary_links.add(
        TemporaryLink(
            clip_id=clip.id, code_hash=hash_code(CODE), code_prefix=CODE[:6], audience=LinkAudience.ANYONE,
            actions=frozenset({Action.VIEW}), expires_at=now + timedelta(days=1), created_by=clip.owner_id,
            created_at=now,
        )
    )
    _as(app, user_factory())

    response = client.post(f"/links/{CODE}/comments", json={"text": "hola"})
    assert (response.status_code, response.json()) == (404, {"detail": "Link not found"})
