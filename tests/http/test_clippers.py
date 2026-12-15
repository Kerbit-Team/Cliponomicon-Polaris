"""Clipper profiles over HTTP (B-073): public listing, profile and avatar; the user's own star clip."""

from uuid import uuid4

import pytest

from app.modules.access.public import ANONYMOUS, AccessRule, Action, Effect, Scope
from app.modules.accounts.wiring import get_current_user, get_optional_current_user
from app.modules.clippers.wiring import get_category_names, get_clipper_profile_repository, get_clipper_users
from app.modules.videos.public import VideoProcessingStatus
from app.modules.videos.wiring import get_video_repository
from tests.factories import make_video_category
from tests.fakes import FakeCategoryNames, FakeClipperProfileRepository, FakeClipperUsers

PNG = b"\x89PNG\r\n\x1a\nimage"


@pytest.fixture
def world(app, video_repository, video_factory, user_factory, access_rules):
    profiles = FakeClipperProfileRepository()
    ana, bea = user_factory(username="ana"), user_factory(username="bea")
    users = FakeClipperUsers({ana.id: ("ana", "Ana", PNG), bea.id: ("bea", None, None)})
    games = make_video_category(name="Juegos")
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_clipper_profile_repository] = lambda: profiles
    app.dependency_overrides[get_clipper_users] = lambda: users
    app.dependency_overrides[get_category_names] = lambda: FakeCategoryNames({games.id: "Juegos"})

    def clip(owner, **kwargs):
        kwargs.setdefault("processing_status", VideoProcessingStatus.READY)
        return video_repository.add(video_factory(owner_id=owner.id, thumbnail_path="thumbnails/x.jpg", **kwargs))

    class World:
        pass

    world = World()
    world.ana, world.bea, world.games, world.clip, world.profiles = ana, bea, games, clip, profiles
    world.hide = lambda clip_id: access_rules.add(AccessRule(ANONYMOUS, Effect.BLOCK, Action.VIEW, Scope.clip(clip_id)))
    return world


def _as(app, user) -> None:
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = lambda: user


@pytest.mark.http
def test_a_clipper_appears_with_its_star_clip_and_anyone_reads_it(app, client, world):
    star = world.clip(world.ana, category_ids=[world.games.id])
    _as(app, world.ana)
    assert client.put("/me/clipper/star-clip", json={"video_id": str(star.id)}).status_code == 204
    _as(app, None)

    listing = client.get("/clippers").json()
    assert (listing["total"], listing["limit"], listing["offset"]) == (1, 20, 0)
    assert listing["items"][0] == {
        "user_id": str(world.ana.id),
        "username": "ana",
        "display_name": "Ana",
        "avatar_url": f"/clippers/{world.ana.id}/avatar",
        "clip_count": 1,
        "star_category": {"id": str(world.games.id), "name": "Juegos"},
        "star_clip": {"id": str(star.id), "title": star.title, "thumbnail_url": f"/videos/{star.id}/thumbnail?v=0"},
        "last_clip_at": listing["items"][0]["last_clip_at"],
    }
    assert client.get(f"/clippers/{world.ana.id}").json()["username"] == "ana"
    avatar = client.get(f"/clippers/{world.ana.id}/avatar")
    assert (avatar.status_code, avatar.content, avatar.headers["content-type"]) == (200, PNG, "image/png")


@pytest.mark.http
def test_a_user_without_public_clips_has_no_profile_nor_avatar(app, client, world):
    hidden = world.clip(world.bea)
    world.hide(hidden.id)
    _as(app, world.bea)
    assert client.put("/me/clipper/star-clip", json={"video_id": str(hidden.id)}).status_code == 422
    _as(app, None)
    assert client.get(f"/clippers/{world.bea.id}").status_code == 404
    assert client.get(f"/clippers/{world.ana.id}/avatar").status_code == 404
    assert client.get(f"/clippers/{uuid4()}").status_code == 404
    assert client.get("/clippers").json()["total"] == 0


@pytest.mark.http
def test_the_star_clip_needs_a_session_and_an_own_public_ready_clip(app, client, world):
    own, pending, foreign = (
        world.clip(world.ana), world.clip(world.ana, processing_status=VideoProcessingStatus.PENDING), world.clip(world.bea)
    )
    _as(app, None)
    assert client.put("/me/clipper/star-clip", json={"video_id": str(own.id)}).status_code == 401
    _as(app, world.ana)
    assert client.put("/me/clipper/star-clip", json={"video_id": str(pending.id)}).status_code == 422
    assert client.put("/me/clipper/star-clip", json={"video_id": str(foreign.id)}).status_code == 422
    assert client.put("/me/clipper/star-clip", json={"video_id": str(uuid4())}).status_code == 404
    assert client.put("/me/clipper/star-clip", json={"video": "x"}).status_code == 422
    assert client.put("/me/clipper/star-clip", json={"video_id": str(own.id)}).status_code == 204
    assert client.delete("/me/clipper/star-clip").status_code == 204
    assert client.get(f"/clippers/{world.ana.id}").json()["star_clip"] is None


@pytest.mark.http
def test_the_listing_searches_and_pages(app, client, world):
    star = world.clip(world.ana)
    world.clip(world.ana)
    world.clip(world.bea)
    _as(app, world.ana)
    client.put("/me/clipper/star-clip", json={"video_id": str(star.id)})  # creates ana's profile, counted
    _as(app, world.bea)
    client.delete("/me/clipper/star-clip")  # and bea's
    _as(app, None)

    assert [item["username"] for item in client.get("/clippers").json()["items"]] == ["ana", "bea"]  # 2 clips, then 1
    assert [item["username"] for item in client.get("/clippers?q=be").json()["items"]] == ["bea"]
    assert [item["username"] for item in client.get("/clippers?limit=1&offset=1").json()["items"]] == ["bea"]
    assert client.get("/clippers?limit=0").status_code == 422
