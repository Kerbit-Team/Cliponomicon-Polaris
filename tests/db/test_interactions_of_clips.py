"""What a page of clips shows of its interactions (B-100): read in SQL at once, whatever the number of clips."""

from dataclasses import replace
from datetime import datetime
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from app.modules.accounts.infrastructure.models import UserModel
from app.modules.interactions.domain.comments import VideoComment
from app.modules.interactions.infrastructure.repository import (
    SqlAlchemyCommentRepository,
    SqlAlchemyInteractionRepository,
    SqlAlchemyViewRepository,
)
from app.modules.accounts.wiring import get_user_names
from app.modules.catalog.domain.catalog import VideoCategoryCreate, VideoTagCreate
from app.modules.catalog.infrastructure.repository import SqlAlchemyVideoCategoryRepository, SqlAlchemyVideoTagRepository
from app.modules.catalog.wiring import get_read_catalog
from app.modules.media.wiring import get_files_of_clips
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.modules.videos.wiring import get_interactions_of_clips, get_video_repository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.session import get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video

T0 = datetime(2026, 12, 15, 12, 0)


def _clips(session, owner, count):
    owner_id = UUID(owner.id)
    return [
        sql_upload_video(session).execute(
            UploadVideoCommand(
                owner_id=owner_id, title=f"clip {index}", description="", original_filename="clip.mp4",
                content_type="video/mp4", file=BytesIO(b"video"),
            ),
            Actor(id=owner_id, role=Role.USER),
        ).id
        for index in range(count)
    ]


@pytest.mark.db
def test_the_interactions_of_several_clips_come_together(session, owner) -> None:
    other = UserModel(username="other", display_name="Other", password_hash="x", ldap=False, role="user", is_active=True)
    session.add(other)
    session.flush()
    me, them = UUID(owner.id), UUID(other.id)
    busy, quiet, outside = _clips(session, owner, 3)
    interactions, views = SqlAlchemyInteractionRepository(session), SqlAlchemyViewRepository(session)
    comments = SqlAlchemyCommentRepository(session)
    interactions.add_favorite(busy, me)
    interactions.add_favorite(quiet, them)  # someone else's favorite
    interactions.add_favorite(outside, me)  # not asked for
    for user, reaction in ((me, "like"), (them, "like"), (me, "fire")):
        interactions.set_reaction(busy, user, reaction)
    views.mark_seen([busy, quiet, outside], me, T0)
    views.unmark(quiet, me)
    kept = VideoComment(id=uuid4(), video_id=busy, author_id=me, text="hola", created_at=T0)
    comments.add(kept)
    comments.add(replace(kept, id=uuid4()))
    gone = comments.add(replace(kept, id=uuid4()))
    comments.save(replace(gone, deleted_at=T0, deleted_by=me))
    SqlAlchemyUnitOfWork(session).commit()
    of_clips = get_interactions_of_clips(session)

    mine = of_clips.read([busy, quiet], me)
    assert mine.favorite_ids == {busy}
    assert mine.reaction_counts == {busy: {"like": 2, "fire": 1}}
    assert mine.comment_counts == {busy: 2}
    assert mine.seen_at == {busy: T0}
    assert of_clips.seen_ids(me) == {busy, outside}

    anonymous = of_clips.read([busy, quiet], None)
    assert (anonymous.favorite_ids, anonymous.seen_at) == (set(), None)
    assert anonymous.reaction_counts == mine.reaction_counts

    empty = of_clips.read([], me)
    assert (empty.favorite_ids, empty.reaction_counts, empty.comment_counts, empty.seen_at) == (set(), {}, {}, {})


@pytest.mark.db
def test_a_listing_makes_the_same_queries_for_one_clip_as_for_many(app, client, engine, session_factory, session, owner) -> None:
    category = SqlAlchemyVideoCategoryRepository(session).create(VideoCategoryCreate(name="Juegos"))
    tag = SqlAlchemyVideoTagRepository(session).create(VideoTagCreate(name="boss"))
    for clip in _clips(session, owner, 5):
        SqlAlchemyVideoRepository(session).update_metadata(clip, category_ids=[category.id], tag_ids=[tag.id])
    SqlAlchemyUnitOfWork(session).commit()
    app.dependency_overrides.pop(get_user_names)
    app.dependency_overrides.pop(get_read_catalog)
    app.dependency_overrides.pop(get_interactions_of_clips)
    app.dependency_overrides.pop(get_files_of_clips)
    app.dependency_overrides[get_video_repository] = lambda: get_video_repository(session)

    def request_session():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = request_session
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda conn, cursor, statement, *rest: statements.append(statement))

    def queries(limit: int) -> int:
        session.expire_all()
        statements.clear()
        items = client.get(f"/videos?limit={limit}").json()["items"]
        assert [[c["name"] for c in i["categories"] + i["tags"]] for i in items] == [["Juegos", "boss"]] * limit
        assert {item["owner"]["username"] for item in items} == {"owner"}
        return len(statements)

    assert queries(1) == queries(5)
