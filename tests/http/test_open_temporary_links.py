"""Opening a temporary link (B-069, decision 28b): the clip, its files, reactions and favorite."""

from datetime import timedelta

import pytest

from app.modules.access.domain.links import LinkAudience, TemporaryLink, hash_code
from app.modules.access.public import ANONYMOUS, REGISTERED, AccessRule, Action, Effect, Scope
from app.modules.accounts.wiring import get_current_user, get_optional_current_user
from app.modules.media.domain.media import VideoVariantType
from app.modules.videos.public import VideoProcessingStatus
from app.modules.media.wiring import get_video_storage
from app.modules.videos.wiring import get_video_repository
from app.shared.infrastructure.db.types import utc_now
from tests.factories import make_video_variant

CODE = "a-code-of-22-chars-xyz"
FILES = ("/stream", "/thumbnail", "/download", "/clip")


@pytest.fixture
def clip(app, tmp_path, video_factory, video_repository, video_storage, access_rules):
    """A ready clip, with its files, that the ACL hides from everyone but its owner."""
    video = video_repository.add(video_factory(processing_status=VideoProcessingStatus.READY))
    video_repository.variants[video.id] = [make_video_variant(video_id=video.id)]
    for name, paths, key in (
        ("original.mp4", video_storage.original_paths, video.id),
        ("thumb.jpg", video_storage.thumbnail_paths, video.id),
        ("low.mp4", video_storage.variant_paths, (video.id, VideoVariantType.LOW_H264.value)),
    ):
        path = tmp_path / name
        path.write_bytes(b"bytes")
        paths[key] = path
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_video_storage] = lambda: video_storage
    for subject in (ANONYMOUS, REGISTERED):
        access_rules.add(AccessRule(subject, Effect.BLOCK, Action.VIEW, Scope.clip(video.id)))
    return video


def _link(temporary_links, video, actions=(Action.VIEW,), audience=LinkAudience.ANYONE, code=CODE, **changes):
    now = utc_now()
    values = dict(
        clip_id=video.id, code_hash=hash_code(code), code_prefix=code[:6], audience=audience,
        actions=frozenset(actions), expires_at=now + timedelta(days=1), created_by=video.owner_id, created_at=now,
    )
    return temporary_links.add(TemporaryLink(**(values | changes)))


def _as(app, user) -> None:
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user is None:
        app.dependency_overrides.pop(get_current_user, None)  # no session: the real dependency answers 401
    else:
        app.dependency_overrides[get_current_user] = lambda: user


@pytest.mark.http
def test_a_link_opens_a_clip_the_acl_hides(app, client, clip, temporary_links) -> None:
    link = _link(temporary_links, clip, actions=(Action.VIEW, Action.EMBED))
    _as(app, None)

    opened = client.get(f"/links/{CODE}")

    assert opened.status_code == 200
    body = opened.json()
    assert (body["id"], body["link_actions"]) == (str(clip.id), ["view", "embed"])
    assert body["link_expires_at"] == link.expires_at.isoformat()
    assert client.get(f"/videos/{clip.id}").status_code == 403  # the clip's own routes still follow the ACL
    assert client.get(f"/links/{CODE}/stream").status_code == 200
    assert client.get(f"/links/{CODE}/thumbnail").status_code == 200
    assert client.get(f"/links/{CODE}/clip").status_code == 200
    assert client.get(f"/links/{CODE}/download").status_code == 404  # «download» not given


@pytest.mark.http
def test_only_opening_the_link_counts_as_a_use(app, client, clip, temporary_links) -> None:
    link = _link(temporary_links, clip, actions=tuple(Action))
    _as(app, None)

    client.get(f"/links/{CODE}")
    client.get(f"/links/{CODE}")
    for path in FILES:
        client.get(f"/links/{CODE}{path}")

    stored = temporary_links.get(link.id)
    assert stored.uses == 2 and stored.last_used_at is not None


@pytest.mark.http
@pytest.mark.parametrize(
    "case",
    ["unknown", "too long", "expired", "revoked", "registered only", "clip deleted", "action not given"],
)
def test_every_failure_is_the_same_404(app, client, clip, temporary_links, video_repository, case) -> None:
    now = utc_now()
    changes = {
        "expired": {"expires_at": now - timedelta(seconds=1)},
        "revoked": {"revoked_at": now},
        "registered only": {"audience": LinkAudience.REGISTERED},
    }.get(case, {})
    link = _link(temporary_links, clip, actions=(Action.VIEW,), **changes)
    code = {"unknown": "not-a-code-at-all-0000", "too long": "x" * 500}.get(case, CODE)
    if case == "clip deleted":
        video_repository.delete(clip.id)
    _as(app, None)

    paths = ["/download"] if case == "action not given" else ["", *FILES[:2]]
    for path in paths:
        response = client.get(f"/links/{code}{path}")
        assert (response.status_code, response.json()) == (404, {"detail": "Link not found"}), path
    assert temporary_links.get(link.id).uses == 0


@pytest.mark.http
def test_a_registered_only_link_works_with_a_session(app, client, clip, temporary_links, user_factory) -> None:
    _link(temporary_links, clip, audience=LinkAudience.REGISTERED, actions=(Action.VIEW, Action.DOWNLOAD))
    _as(app, user_factory())

    assert client.get(f"/links/{CODE}").status_code == 200
    assert client.get(f"/links/{CODE}/download").status_code == 200


@pytest.mark.http
def test_reacting_and_favorite_through_a_link_need_interact_and_a_session(
    app, client, clip, temporary_links, user_factory
) -> None:
    _link(temporary_links, clip, actions=(Action.VIEW, Action.INTERACT))
    _as(app, None)
    assert client.post(f"/links/{CODE}/favorite").status_code == 401
    assert client.post(f"/links/{CODE}/reactions", json={"reaction_type": "🔥"}).status_code == 401

    _as(app, user_factory())
    assert client.post(f"/links/{CODE}/favorite").status_code == 204
    assert client.post(f"/links/{CODE}/reactions", json={"reaction_type": "🔥"}).status_code == 200
    detail = client.get(f"/links/{CODE}").json()
    assert detail["reactions"] == [{"type": "🔥", "count": 1}] and detail["is_favorite"] is True
    assert client.delete(f"/links/{CODE}/reactions").status_code == 204
    assert client.delete(f"/links/{CODE}/favorite").status_code == 204


@pytest.mark.http
def test_without_interact_the_link_does_not_let_react(app, client, clip, temporary_links, user_factory) -> None:
    _link(temporary_links, clip, actions=(Action.VIEW,))
    _as(app, user_factory())

    for response in (
        client.post(f"/links/{CODE}/favorite"),
        client.post(f"/links/{CODE}/reactions", json={"reaction_type": "🔥"}),
    ):
        assert (response.status_code, response.json()) == (404, {"detail": "Link not found"})


@pytest.mark.http
def test_a_link_opens_only_its_own_clip(app, client, clip, temporary_links, video_factory, video_repository) -> None:
    other = video_repository.add(video_factory(processing_status=VideoProcessingStatus.READY))
    _link(temporary_links, clip)
    _as(app, None)

    assert client.get(f"/links/{CODE}").json()["id"] == str(clip.id)
    assert client.get(f"/videos/{other.id}").status_code == 200  # untouched: other has no rules
