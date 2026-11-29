"""``Comments`` (B-071, decision 34): who reads, writes, edits and deletes."""

from datetime import datetime
from uuid import uuid4

import pytest

from app.modules.access.public import Action, ClipFacts
from app.modules.interactions.application.comments import (
    CommentNotFoundError,
    CommentPermissionError,
    Comments,
    CommentsConsole,
)
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError
from app.modules.interactions.domain.comments import CommentLengthError
from app.shared.domain.actor import Actor, Role
from tests.factories import make_video
from tests.fakes import FakeAuditLog, FakeAuthorNames, FakeClock, FakeCommentRepository, FakeUnitOfWork, FakeVideoRepository

NOW = datetime(2026, 11, 29, 12, 0, 0)
owner = Actor(id=uuid4(), role=Role.USER, name="owner")
author = Actor(id=uuid4(), role=Role.USER, name="author")
other = Actor(id=uuid4(), role=Role.USER, name="other")
admin = Actor(id=uuid4(), role=Role.ADMIN, name="admin")


class Lookup:
    def __init__(self, videos) -> None:
        self.videos = videos

    def facts(self, video_id):
        video = self.videos.get_by_id(video_id)
        return ClipFacts(id=video.id, owner_id=video.owner_id) if video else None


class Acl:
    """Allows every action but those in ``denied``."""

    def __init__(self) -> None:
        self.denied: set[Action] = set()

    def can(self, actor, action, clip) -> bool:
        return action not in self.denied


@pytest.fixture
def world():
    videos, uow, audit, clock, acl = FakeVideoRepository(), FakeUnitOfWork(), FakeAuditLog(), FakeClock(NOW), Acl()
    clip = videos.add(make_video(owner_id=owner.id))
    repository = FakeCommentRepository(videos)
    names = FakeAuthorNames({author.id: "author", admin.id: "admin"})
    comments = Comments(Lookup(videos), repository, names, uow, acl, audit, clock, lambda: 10)
    return clip, repository, uow, audit, clock, acl, comments


@pytest.mark.unit
def test_posting_trims_the_text_and_checks_its_length(world) -> None:
    clip, repository, uow, *_, comments = world

    posted = comments.post(clip.id, author, "  hola  ")

    assert (repository.get(posted.id).text, posted.created_at, uow.commits) == ("hola", NOW, 1)
    for text in ("   ", "x" * 11):
        with pytest.raises(CommentLengthError):
            comments.post(clip.id, author, text)


@pytest.mark.unit
def test_reading_needs_view_and_writing_needs_interact(world) -> None:
    clip, _, _, _, _, acl, comments = world
    comments.post(clip.id, author, "hola")

    acl.denied = {Action.INTERACT}
    page = comments.list(clip.id, None, 10, 0)
    assert page.page.total == 1 and page.authors == {author.id: "author"} and page.clip_owner_id == owner.id
    with pytest.raises(ClipNotVisibleError):
        comments.post(clip.id, author, "otra")

    acl.denied = {Action.VIEW}
    with pytest.raises(ClipNotVisibleError):
        comments.list(clip.id, None, 10, 0)
    with pytest.raises(ClipNotFoundError):
        comments.list(uuid4(), author, 10, 0)


@pytest.mark.unit
def test_only_the_author_edits_and_editing_needs_interact(world) -> None:
    clip, repository, _, _, clock, acl, comments = world
    posted = comments.post(clip.id, author, "hola")
    clock.advance(minutes=5)

    edited = comments.edit(clip.id, posted.id, author, " adiós ")

    assert (edited.text, edited.edited_at) == ("adiós", clock())
    for actor in (owner, admin, other):
        with pytest.raises(CommentPermissionError):
            comments.edit(clip.id, posted.id, actor, "no")
    acl.denied = {Action.INTERACT}
    with pytest.raises(ClipNotVisibleError):
        comments.edit(clip.id, posted.id, author, "no")


@pytest.mark.unit
def test_author_owner_and_admins_delete_logically_without_interact(world) -> None:
    clip, repository, _, audit, clock, acl, comments = world
    by_author, by_owner, by_admin = (comments.post(clip.id, author, text) for text in ("a", "b", "c"))
    acl.denied = {Action.INTERACT, Action.VIEW}  # deleting needs no ACL

    with pytest.raises(CommentPermissionError):
        comments.delete(clip.id, by_author.id, other)
    comments.delete(clip.id, by_author.id, author)
    comments.delete(clip.id, by_owner.id, owner)
    comments.delete(clip.id, by_admin.id, admin)
    clock.advance(hours=1)
    comments.delete(clip.id, by_admin.id, admin)  # again: keeps the first deletion

    stored = repository.get(by_admin.id)
    assert (stored.deleted_at, stored.deleted_by, stored.text) == (NOW, admin.id, "c")
    assert repository.get(by_owner.id).deleted_by == owner.id
    # Only the admin on someone else's comment and clip is audited.
    assert [(entry.action, entry.entity_id) for entry in audit.entries] == [("interactions.comment.delete", str(by_admin.id))]
    acl.denied = set()
    with pytest.raises(CommentPermissionError):
        comments.edit(clip.id, by_author.id, author, "tarde")  # a deleted comment is not edited


@pytest.mark.unit
def test_a_comment_is_not_reached_through_another_clip(world) -> None:
    clip, repository, *_, comments = world
    posted = comments.post(clip.id, author, "hola")
    another = repository.video_repository.add(make_video(owner_id=author.id))

    for action in (lambda: comments.edit(another.id, posted.id, author, "x"), lambda: comments.delete(another.id, posted.id, author)):
        with pytest.raises(CommentNotFoundError):
            action()


@pytest.mark.unit
def test_the_console_is_for_admins_and_lists_newest_first(world) -> None:
    clip, repository, _, _, clock, _, comments = world
    first = comments.post(clip.id, author, "primero")
    clock.advance(minutes=1)
    second = comments.post(clip.id, admin, "segundo")
    console = CommentsConsole(repository, comments.authors, comments)

    with pytest.raises(CommentPermissionError):
        console.list(author)
    views = console.list(admin)
    assert [view.comment.id for view in views] == [second.id, first.id]
    assert (views[1].clip_title, views[1].author_name) == (clip.title, "author")

    console.delete(admin, first.id)
    assert console.list(admin)[1].deleted_by_name == "admin"
    with pytest.raises(CommentNotFoundError):
        console.delete(admin, uuid4())
