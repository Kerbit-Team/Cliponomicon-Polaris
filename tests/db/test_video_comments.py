"""Comments in SQL (B-071): order, paging, deletion and ``comment_count`` in the listing's own query."""

from dataclasses import replace
from datetime import datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.modules.accounts.infrastructure.models import UserModel
from app.modules.interactions.domain.comments import VideoComment
from app.modules.interactions.infrastructure.repository import SqlAlchemyCommentRepository, SqlAlchemyInteractionRepository
from app.modules.interactions.wiring import _AccountsAuthorNames
from app.modules.videos.application.upload_video import UploadVideoCommand
from app.modules.videos.domain.ports import VideoListFilters
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.db.builders import sql_upload_video

T0 = datetime(2026, 11, 29, 12, 0, 0, 123456)


def _clips(session, owner, count):
    owner_id = UUID(owner.id)
    return [
        sql_upload_video(session).execute(
            UploadVideoCommand(
                owner_id=owner_id, title=f"clip {index}", description="", original_filename="clip.mp4",
                content_type="video/mp4", file=BytesIO(b"video"),
            ),
            Actor(id=owner_id, role=Role.USER),
        )
        for index in range(count)
    ]


def _comment(clip, author_id, minutes, text="hola"):
    return VideoComment(id=uuid4(), video_id=clip.id, author_id=author_id, text=text, created_at=T0 + timedelta(minutes=minutes))


@pytest.mark.db
def test_comments_page_oldest_first_and_a_deleted_one_keeps_its_place(session, owner) -> None:
    (clip,) = _clips(session, owner, 1)
    repository, author = SqlAlchemyCommentRepository(session), UUID(owner.id)
    later, earlier, middle = (repository.add(_comment(clip, author, minutes)) for minutes in (2, 0, 1))
    repository.save(replace(middle, text="editado", edited_at=T0, deleted_at=T0, deleted_by=author))
    SqlAlchemyUnitOfWork(session).commit()

    first = repository.of_clip(clip.id, 2, 0)
    assert first.total == 3 and [c.id for c in first.items] == [earlier.id, middle.id]
    assert [c.id for c in repository.of_clip(clip.id, 2, 2).items] == [later.id]
    stored = repository.get(middle.id)
    assert (stored.text, stored.edited_at, stored.deleted_at, stored.deleted_by) == ("editado", T0, T0, author)
    assert repository.counts([clip.id, uuid4()]) == {clip.id: 2}
    assert [c.id for c, title in repository.all_with_titles()] == [later.id, middle.id, earlier.id]
    assert _AccountsAuthorNames(session).usernames([author, uuid4()]) == {author: "owner"}


@pytest.mark.db
def test_comment_count_comes_with_the_listing_the_detail_and_my_favorites(session, owner) -> None:
    busy, quiet = _clips(session, owner, 2)
    comments, author = SqlAlchemyCommentRepository(session), UUID(owner.id)
    kept = comments.add(_comment(busy, author, 0))
    gone = comments.add(_comment(busy, author, 1))
    comments.save(replace(gone, deleted_at=T0, deleted_by=author))
    comments.add(_comment(busy, author, 2))
    SqlAlchemyInteractionRepository(session).add_favorite(busy.id, author)
    SqlAlchemyUnitOfWork(session).commit()
    videos = SqlAlchemyVideoRepository(session)

    listed = {v.id: v.comment_count for v in videos.list_visible(filters=VideoListFilters(), limit=10, offset=0).items}
    assert listed == {busy.id: 2, quiet.id: 0}
    assert videos.get_by_id(busy.id).comment_count == 2
    assert videos.update_metadata(busy.id, title="otro").comment_count == 2
    favorites = SqlAlchemyInteractionRepository(session).list_favorites(user_id=author, access=None, limit=10, offset=0)
    assert [v.comment_count for v in favorites.items] == [2]
    assert kept.id in {c.id for c in comments.of_clip(busy.id, 10, 0).items}


@pytest.mark.db
def test_deleting_the_clip_or_the_author_deletes_their_comments(session, owner) -> None:
    (clip,) = _clips(session, owner, 1)
    other = UserModel(username="other", display_name="Other", password_hash="x", ldap=False, role="user", is_active=True)
    session.add(other)
    session.flush()
    comments = SqlAlchemyCommentRepository(session)
    comments.add(_comment(clip, UUID(owner.id), 0))
    by_other = comments.add(_comment(clip, UUID(other.id), 1))
    SqlAlchemyUnitOfWork(session).commit()

    session.delete(other)
    SqlAlchemyUnitOfWork(session).commit()
    session.expire_all()
    assert comments.get(by_other.id) is None and comments.of_clip(clip.id, 10, 0).total == 1

    SqlAlchemyVideoRepository(session).delete(clip.id)
    SqlAlchemyUnitOfWork(session).commit()
    from app.modules.interactions.infrastructure.models import VideoCommentModel

    assert session.scalars(select(VideoCommentModel)).all() == []
