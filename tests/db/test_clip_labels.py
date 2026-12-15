"""The names a page of clips is shown with, which other modules keep: read in SQL at once (B-086)."""

from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from app.modules.accounts.infrastructure.repository import SqlAlchemyUserRepository
from app.modules.accounts.wiring import get_user_names
from app.modules.catalog.domain.catalog import VideoCategoryCreate, VideoTagCreate
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoCategoryRepository, SqlAlchemyVideoTagRepository
from app.modules.catalog.wiring import get_read_catalog
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.entrypoints.clip_labels import ReadClipLabels
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video


def _clip(session, owner, category_ids=(), tag_ids=()):
    command = UploadVideoCommand(
        owner_id=UUID(owner.id), title="clip", description="", original_filename="clip.mp4", content_type="video/mp4",
        file=BytesIO(b"video"), category_ids=list(category_ids), tag_ids=list(tag_ids),
    )
    return sql_upload_video(session).execute(command, Actor(id=UUID(owner.id), role=Role.USER))


@pytest.mark.db
def test_owners_categories_and_tags_of_several_clips_take_one_query_each(session, owner, engine) -> None:
    categories, tags = SqlAlchemyVideoCategoryRepository(session), SqlAlchemyVideoTagRepository(session)
    games, music = (categories.create(VideoCategoryCreate(name=name)) for name in ("Juegos", "Música"))
    boss, intro, unused = (tags.create(VideoTagCreate(name=name)) for name in ("boss", "intro", "unused"))
    full = _clip(session, owner, [games.id, music.id], [boss.id, intro.id])
    half, bare = _clip(session, owner, [games.id]), _clip(session, owner)
    labels = ReadClipLabels(get_user_names(session), get_read_catalog(categories, tags))

    queries: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda conn, cursor, statement, *rest: queries.append(statement))
    found = labels.read([full, half, bare])
    assert len(queries) == 3
    assert found.owner(full).username == "owner" and found.owner(full) == found.owner(bare)
    assert [c.id for c in found.categories(full)] == full.category_ids  # in the order of the clip
    assert {c.name for c in found.categories(full)} == {"Juegos", "Música"}
    assert {t.name for t in found.tags(full)} == {"boss", "intro"}
    assert [c.name for c in found.categories(half)] == ["Juegos"] and found.tags(half) == []
    assert found.categories(bare) == [] and unused.id not in found.catalog.tags

    queries.clear()
    labels.read([bare])
    assert len(queries) == 1  # only its owner: there is nothing else to look up


@pytest.mark.db
def test_a_deleted_category_leaves_the_clip(session, owner) -> None:
    categories, tags = SqlAlchemyVideoCategoryRepository(session), SqlAlchemyVideoTagRepository(session)
    games, music = (categories.create(VideoCategoryCreate(name=name)) for name in ("Juegos", "Música"))
    stale = _clip(session, owner, [games.id, music.id])
    categories.delete(games.id)
    SqlAlchemyUnitOfWork(session).commit()
    labels = ReadClipLabels(get_user_names(session), get_read_catalog(categories, tags))

    assert [c.name for c in labels.read([stale]).categories(stale)] == ["Música"]  # read before it was deleted
    assert SqlAlchemyVideoRepository(session).get_by_id(stale.id).category_ids == [music.id]
    assert get_read_catalog(categories, tags).read([uuid4()], [uuid4()]).categories == {}


@pytest.mark.db
def test_a_new_name_shows_at_once_and_a_deleted_account_is_not_there(session, owner) -> None:
    clip, names = _clip(session, owner), get_user_names(session)

    SqlAlchemyUserRepository(session).update(clip.owner_id, username="ana", display_name="Ana")
    SqlAlchemyUnitOfWork(session).commit()

    name = names.read([clip.owner_id, uuid4()])[clip.owner_id]
    assert (name.username, name.display_name) == ("ana", "Ana")
    assert names.read([uuid4()]) == {} == names.read([])


@pytest.mark.db
def test_the_names_tell_who_has_an_avatar_and_give_it(session, owner) -> None:
    owner_id, names = UUID(owner.id), get_user_names(session)
    assert names.read([owner_id])[owner_id].has_avatar is False and names.avatar(owner_id) is None

    SqlAlchemyUserRepository(session).update(owner_id, avatar_image=b"GIF89a image")
    SqlAlchemyUnitOfWork(session).commit()

    assert names.read([owner_id])[owner_id].has_avatar is True
    assert names.avatar(owner_id) == (b"GIF89a image", "image/gif") and names.avatar(uuid4()) is None
