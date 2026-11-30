"""Backoffice «Comentarios» (B-071)."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.core.action_guard import MateuForbiddenException
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.access.public import ClipFacts
from app.modules.interactions.application.comments import Comments, CommentsConsole
from app.modules.interactions.domain.comments import VideoComment
from app.modules.interactions.entrypoints import backoffice as interactions_backoffice
from tests.factories import make_video
from tests.fakes import FakeAuditLog, FakeAuthorNames, FakeClock, FakeCommentRepository, FakeUnitOfWork, FakeVideoRepository

NOW = FakeClock().now


class Lookup:
    def __init__(self, videos) -> None:
        self.videos = videos

    def facts(self, video_id):
        video = self.videos.get_by_id(video_id)
        return ClipFacts(id=video.id, owner_id=video.owner_id) if video else None


class AllowAll:
    def can(self, actor, action, clip) -> bool:
        return True


@pytest.fixture
def screens(monkeypatch):
    ana, boss = uuid4(), uuid4()
    videos = FakeVideoRepository([make_video(title="Remontada", owner_id=ana)])
    clip = next(iter(videos.videos.values()))
    comments, audit = FakeCommentRepository(videos), FakeAuditLog()
    names = FakeAuthorNames({ana: "ana", boss: "boss"})

    def add(minutes, text, **changes):
        return comments.add(
            VideoComment(id=uuid4(), video_id=clip.id, author_id=ana, text=text, created_at=NOW + timedelta(minutes=minutes), **changes)
        )

    add(0, "primero")
    edited = add(1, "segundo", edited_at=NOW)
    newest = add(2, "x" * 300)
    comments.save(replace(edited, deleted_at=NOW, deleted_by=boss))

    @contextmanager
    def console():
        manage = Comments(Lookup(videos), comments, names, FakeUnitOfWork(), AllowAll(), audit, FakeClock(), lambda: 2000)
        yield CommentsConsole(comments, names, manage)

    monkeypatch.setattr(interactions_backoffice, "_open_comments_console", console)
    mateu = MateuTest(interactions_backoffice)

    def open_as(role: str):
        return mateu.open("/comments", Identity(roles=(role,), name=role, claims={"sub": str(boss)}))

    return SimpleNamespace(open_as=open_as, comments=comments, audit=audit, newest=newest)


def rows(screen) -> list[tuple]:
    return [(row["clip"], row["author"], row["text"][:8], row["state"], row["deletedBy"]) for row in screen.listing().rows]


@pytest.mark.http
def test_only_admins_open_it(screens) -> None:
    with pytest.raises(MateuForbiddenException):
        screens.open_as("user")
    assert screens.open_as("admin") is not None


@pytest.mark.http
def test_every_comment_newest_first_with_state(screens) -> None:
    screen = screens.open_as("admin")

    assert rows(screen) == [
        ("Remontada", "ana", "xxxxxxxx", "Visible", ""),
        ("Remontada", "ana", "segundo", "Eliminado", "boss"),
        ("Remontada", "ana", "primero", "Visible", ""),
    ]
    assert len(screen.listing().rows[0]["text"]) == 201  # long texts are cut, with «…»


@pytest.mark.http
def test_filter_by_state_and_search_by_text_clip_or_author(screens) -> None:
    assert [r[2] for r in rows(screens.open_as("admin").listing().filter("state", "DELETED"))] == ["segundo"]
    assert [r[2] for r in rows(screens.open_as("admin").listing().search("prim"))] == ["primero"]
    assert len(rows(screens.open_as("admin").listing().search("remontada"))) == 3


@pytest.mark.http
def test_an_admin_deletes_a_comment_and_it_is_audited(screens) -> None:
    screen = screens.open_as("admin")
    screen.listing().rows[0].select()

    result = next(button for button in screen.buttons if button.label == "Borrar").press()

    assert result.last_message.text == "Comentarios borrados: 1."
    assert screens.comments.get(screens.newest.id).deleted
    assert [entry.action for entry in screens.audit.entries] == ["interactions.comment.delete"]


@pytest.mark.http
def test_menu_has_the_comments_screen(quiet_status_panel) -> None:
    from app.bootstrap.backoffice import status as status_backoffice
    from app.bootstrap.backoffice.shell import build_shell

    shell = MateuTest(build_shell([]), status_backoffice, interactions_backoffice).open(
        "/", Identity(roles=("admin",), name="boss", claims={"sub": "00000000-0000-0000-0000-000000000001"})
    )

    assert "Contenido > Comentarios" in shell.menu
