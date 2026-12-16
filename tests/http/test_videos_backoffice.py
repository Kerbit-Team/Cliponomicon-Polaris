"""Backoffice screen «Vídeos» (step 1.3c-2), driven with Mateu's test client."""

from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from app.modules.media.public import RetryVideoProcessing
from app.modules.videos.public import VideoProcessingStatus
from app.modules.videos.application.delete_video import DeleteVideo
from app.modules.videos.application.get_video import GetVideo
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.entrypoints import backoffice as videos_backoffice
from tests.factories import make_user, make_video, make_video_category, make_video_tag, make_video_variant
from tests.fakes import (
    FakeAuditLog,
    FakeFilesOfClips,
    FakeReadCatalog,
    FakeUserNames,
    FakeClipProcessing,
    FakeProcessingRecords,
    FakeUnitOfWork,
    FakeOutbox,
    FakeVideoRepository,
    FakeVideoStorage,
    FakeAccessRuleRepository,
    FakeRuleTargets,
    open_access,
    rules_console,
)
from app.modules.access.public import REGISTERED, AccessRule, Action, CheckAccess, Effect, Scope


@pytest.fixture
def screens(monkeypatch):
    owner_id = uuid4()
    ready = make_video(
        owner_id=owner_id,
        title="Remontada",
        processing_status=VideoProcessingStatus.READY,
        duration_seconds=75,
        storage_bytes=3 * 1024 * 1024,
        width=1920,
        height=1080,
    )
    failed = make_video(owner_id=owner_id, title="Roto", processing_status=VideoProcessingStatus.FAILED, storage_bytes=2048)
    hidden = make_video(owner_id=owner_id, title="Privado")
    videos = FakeVideoRepository([ready, failed, hidden])
    videos.add_owner(make_user(id=owner_id, username="ana"))
    ready.category_ids.append(videos.add_category(make_video_category(name="Juegos")).id)
    ready.tag_ids.append(videos.add_tag(make_video_tag(name="boss")).id)
    videos.variants[ready.id] = [make_video_variant(video_id=ready.id)]
    storage, queue, uow, audit = FakeVideoStorage(), FakeOutbox(), FakeUnitOfWork(), FakeAuditLog()
    clips, records = FakeClipProcessing(videos), FakeProcessingRecords(videos)
    rule_store = FakeAccessRuleRepository([AccessRule(REGISTERED, Effect.BLOCK, Action.VIEW, Scope.clip(hidden.id))])
    access = CheckAccess(rule_store)

    @contextmanager
    def services():
        yield SimpleNamespace(
            # «Privado» blocks every registered user: admins still see it (decision 27).
            list_videos=ListVideos(videos, access),
            get_video=GetVideo(videos, access),
            delete_video=DeleteVideo(videos, uow, audit),
            retry_processing=RetryVideoProcessing(clips, records, storage, queue, uow, audit),
            files=FakeFilesOfClips(videos),
            catalog=FakeReadCatalog(videos),
            users=FakeUserNames(videos),
            rules=rules_console(rule_store, FakeRuleTargets(videos)),
        )

    monkeypatch.setattr(videos_backoffice, "_open_videos_services", services)
    mateu = MateuTest(videos_backoffice)
    users = {
        "root": make_user(username="root", role=UserRole.SUPER_ADMIN),
        "boss": make_user(username="boss", role=UserRole.ADMIN),
    }

    def open_as(name: str):
        user = users[name]
        identity = Identity(roles=(user.role.value,), name=user.username, claims={"sub": str(user.id)})
        return mateu.open("/videos", identity)

    return SimpleNamespace(
        open_as=open_as, videos=videos, queue=queue, audit=audit, storage=storage,
        ready=ready, failed=failed, hidden=hidden,
    )


def titles(screen) -> set[str]:
    return {row["title"] for row in screen.listing().rows}


def row_of(screen, title: str):
    return next(row for row in screen.listing().rows if row["title"] == title)


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


@pytest.mark.http
@pytest.mark.parametrize(("as_user", "code"), [(None, 401), ("ana", 403)])
def test_videos_screen_is_refused_without_an_admin_session(app, client, as_user, code) -> None:
    ana = make_user(username="ana")
    app.state.backoffice_user_resolver = lambda token: ana
    if as_user:
        client.cookies.set(SESSION_COOKIE, "token-ana", path="/backoffice")

    response = client.post(
        "/backoffice/mateu/v3/sync/videos", json={"route": "videos", "actionId": "", "componentState": {}}
    )

    assert response.status_code == code


@pytest.mark.http
def test_admins_see_every_clip_whatever_its_state(screens) -> None:
    screen = screens.open_as("boss")

    assert titles(screen) == {"Remontada", "Roto", "Privado"}
    row = row_of(screen, "Remontada")
    assert (row["owner"], row["status"], row["duration"], row["size"]) == ("ana", "Listo", "1:15", "3,0 MB")
    assert row_of(screen, "Privado")["size"] == "—"  # not measured yet


@pytest.mark.http
@pytest.mark.parametrize(
    ("direction", "order"),
    [("descending", ["Remontada", "Roto", "Privado"]), ("ascending", ["Roto", "Remontada", "Privado"])],
)
def test_the_clips_are_sorted_by_what_they_take(screens, direction, order) -> None:
    listing = screens.open_as("boss").listing()
    sort = [{"fieldId": "size", "direction": direction}]

    assert [row["title"] for row in listing.filter("sort", sort).listing().rows] == order  # the ones without a figure go last


@pytest.mark.http
def test_filters_and_search(screens) -> None:
    assert titles(screens.open_as("boss").listing().filter("status", "FAILED")) == {"Roto"}
    assert titles(screens.open_as("boss").listing().search("remon")) == {"Remontada"}


@pytest.mark.http
def test_detail_shows_variants_and_the_names_of_its_categories_and_tags(screens) -> None:
    detail = row_of(screens.open_as("boss"), "Remontada").open()

    assert detail.field("resolution").value == "1920×1080"
    assert detail.field("status").value == "Listo"
    assert detail.field("space").value == "3,0 MB"
    assert len(detail.state["variants"]) == 1
    assert (detail.field("categories").value, detail.field("tags").value) == ("Juegos", "boss")


@pytest.mark.http
def test_detail_shows_the_rules_of_the_clip(screens) -> None:
    detail = row_of(screens.open_as("boss"), "Privado").open()

    assert detail.state["accessRules"] == [{"subject": "Registrados", "effect": "Bloquear", "action": "Ver"}]
    assert row_of(screens.open_as("boss"), "Roto").open().state["accessRules"] == []


@pytest.mark.http
def test_admin_cannot_reprocess_or_delete(screens) -> None:
    screen = screens.open_as("boss")
    row_of(screen, "Roto").select()

    assert press(screen, "Reprocesar").last_message.text == "Solo un super admin puede reprocesar vídeos."
    row_of(screen, "Roto").select()
    assert press(screen, "Delete").last_message.text == "Solo un super admin puede borrar vídeos."
    assert screens.queue.messages == [] and screens.videos.get_by_id(screens.failed.id) is not None


@pytest.mark.http
def test_super_admin_reprocesses_a_failed_clip_and_it_is_audited(screens) -> None:
    screen = screens.open_as("root")
    row_of(screen, "Roto").select()

    result = press(screen, "Reprocesar")

    assert result.last_message.text == "En cola para reprocesar: 1."
    assert [m.clip_id for m in screens.queue.messages] == [screens.failed.id]
    assert screens.videos.get_by_id(screens.failed.id).processing_status == VideoProcessingStatus.PENDING
    assert [(e.action, e.result) for e in screens.audit.entries] == [("video.processing.retry", "success")]


@pytest.mark.http
def test_a_ready_clip_is_not_reprocessed(screens) -> None:
    screen = screens.open_as("root")
    row_of(screen, "Remontada").select()

    result = press(screen, "Reprocesar")

    assert result.last_message.text == "En cola: 0. Sin reprocesar: «Remontada»: ya está listo."
    assert screens.queue.messages == []


@pytest.mark.http
def test_super_admin_deletes_a_clip_and_it_is_audited(screens) -> None:
    screen = screens.open_as("root")
    row_of(screen, "Roto").select()

    press(screen, "Delete")

    assert screens.videos.get_by_id(screens.failed.id) is None
    assert screens.storage.deleted_all == []  # the files go in the «videos.clip.deletion» flow
    assert [e.action for e in screens.audit.entries] == ["video.delete"]


@pytest.mark.http
def test_menu_has_the_videos_screen(quiet_status_panel) -> None:
    from app.bootstrap.backoffice import status as status_backoffice
    from app.bootstrap.backoffice.shell import build_shell
    from app.modules.accounts.entrypoints import backoffice as accounts_backoffice

    shell = MateuTest(build_shell([]), status_backoffice, accounts_backoffice, videos_backoffice).open("/", Identity(roles=("admin",), name="boss", claims={"sub": "00000000-0000-0000-0000-000000000001"}))

    assert "Contenido > Vídeos" in shell.menu


@pytest.mark.http
def test_bulk_toolbar_actions_do_not_bubble_in_the_served_payload(app, client, monkeypatch) -> None:
    """B-121: with ``bubble`` the web client loses the click; MateuTest does not show it."""
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    app.state.backoffice_user_resolver = lambda token: root
    client.cookies.set(SESSION_COOKIE, "token-root", path="/backoffice")

    @contextmanager
    def no_videos():
        yield SimpleNamespace(list_videos=ListVideos(FakeVideoRepository([]), open_access()))

    monkeypatch.setattr(videos_backoffice, "_open_videos_services", no_videos)

    response = client.post(
        "/backoffice/mateu/v3/sync/videos", json={"route": "videos", "actionId": "", "componentState": {}}
    )

    assert response.status_code == 200
    actions = response.json()["fragments"][0]["component"]["actions"]
    retry = next(action for action in actions if action["id"] == "action-on-row-retryProcessing")
    assert retry["bubble"] is False
    assert retry["confirmationRequired"] is True
