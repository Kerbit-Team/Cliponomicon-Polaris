"""Backoffice screens «Auditoría» and «Estado» (step 1.3c-4), driven with Mateu's test client."""

from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest

from app.modules.orchestration.domain.model import FlowStatus
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.bootstrap.backoffice import status as status_backoffice
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from app.modules.videos.public import VideoProcessingStatus
from app.modules.videos.application.list_videos import ListVideos
from app.modules.videos.application.storage_use import ReadStorageUse, StorageUse
from app.shared.domain.audit import AuditRecord
from app.shared.domain.workers import WorkerNode
from app.shared.entrypoints import audit_backoffice
from tests.factories import make_user, make_video
from tests.fakes import FakeUserNames, open_access, FakeAuditTrail, FakeUserRepository, FakeVideoRepository, FakeVideoStorage

ADMIN = make_user(username="boss", role=UserRole.ADMIN)


def _identity(user=ADMIN) -> Identity:
    return Identity(roles=(user.role.value,), name=user.username, claims={"sub": str(user.id)})


def _record(id, actor, action, entity_type, entity_id, result, hour, metadata=None) -> AuditRecord:
    return AuditRecord(id, "a", actor, action, entity_type, entity_id, result, metadata, datetime(2026, 11, 26, hour))


@pytest.fixture
def audit_screen(monkeypatch):
    trail = FakeAuditTrail(
        [
            _record("r1", "root", "user.update", "user", "u-1", "success", 10,
                    {"changes": {"role": {"before": "user", "after": "admin"}}}),
            _record("r2", "root", "queue.job.requeue", "queue_job", "job-9", "failed", 11, {"reason": "not_found"}),
            _record("r3", "boss", "video.delete", "video", "v-7", "success", 12),
        ]
    )

    @contextmanager
    def opener():
        yield trail

    monkeypatch.setattr(audit_backoffice, "_open_audit_trail", opener)
    return lambda: MateuTest(audit_backoffice).open("/audit", _identity())


def ids(screen) -> list[str]:
    return [row["id"] for row in screen.listing().rows]


@pytest.mark.http
@pytest.mark.parametrize("route", ["audit", "status"])
def test_screens_are_refused_to_regular_users(app, client, route) -> None:
    ana = make_user(username="ana")
    app.state.backoffice_user_resolver = lambda token: ana
    client.cookies.set(SESSION_COOKIE, "token-ana", path="/backoffice")

    response = client.post(f"/backoffice/mateu/v3/sync/{route}", json={"route": route, "actionId": "", "componentState": {}})

    assert response.status_code == 403


@pytest.mark.http
def test_audit_lists_newest_first_with_spanish_labels(audit_screen) -> None:
    screen = audit_screen()

    assert ids(screen) == ["r3", "r2", "r1"]
    row = screen.listing().rows[1]
    assert (row["actor"], row["action"], row["entity"], row["result"]) == ("root", "queue.job.requeue", "Job job-9", "Fallido")
    assert [button.label for button in screen.buttons] == []  # read only: no create, delete or bulk action


@pytest.mark.http
def test_audit_search_and_filters(audit_screen) -> None:
    assert ids(audit_screen().listing().search("boss")) == ["r3"]
    assert ids(audit_screen().listing().filter("result", "FAILED")) == ["r2"]
    assert ids(audit_screen().listing().filter("entityType", "USER")) == ["r1"]


@pytest.mark.http
def test_audit_detail_shows_the_changes(audit_screen) -> None:
    detail = next(row for row in audit_screen().listing().rows if row["id"] == "r1").open()

    assert detail.field("action").value == "user.update"
    assert '"after": "admin"' in detail.field("metadata").value


def _cards(screen) -> dict[str, dict]:
    """The metric cards of a rendered dashboard, by title."""
    found = {}

    def walk(node):
        if isinstance(node, dict):
            metadata = node.get("metadata") or {}
            if metadata.get("type") == "MetricCard":
                found[metadata["title"]] = {**metadata, "style": node.get("style") or metadata.get("style")}
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(screen.component)
    return found


@pytest.fixture
def status_screen(monkeypatch):
    owner = make_user(username="ana")
    videos = FakeVideoRepository(
        [
            make_video(owner_id=owner.id, title="Roto", processing_status=VideoProcessingStatus.FAILED, storage_bytes=1024**3),
            make_video(owner_id=owner.id, title="Bien", processing_status=VideoProcessingStatus.READY, storage_bytes=2 * 1024**3),
            make_video(owner_id=owner.id, title="Espera"),
        ]
    )
    videos.add_owner(owner)
    users = FakeUserRepository([owner, ADMIN])

    def load(actor):
        return status_backoffice.gather_overview(actor, users, ListVideos(videos, open_access()), FakeUserNames(videos), ReadStorageUse(videos, FakeVideoStorage()))

    monkeypatch.setattr(status_backoffice, "_load_overview", load)
    nats = {"up": True}

    def stored_jobs() -> int:
        if not nats["up"]:
            raise TimeoutError("nats down")
        return 4

    monkeypatch.setattr(
        status_backoffice,
        "_load_messaging",
        lambda: status_backoffice.gather_messaging(
            lambda: {FlowStatus.RUNNING: 2, FlowStatus.DEAD: 1}, lambda: 3, stored_jobs
        ),
    )

    now = datetime(2026, 11, 27, 10, 0, 0)

    def node(name, seconds_ago, stopped=False, memory=None) -> WorkerNode:
        seen = now - timedelta(seconds=seconds_ago)
        return WorkerNode(name, "host", now - timedelta(hours=1), seen, stopped, 2, 1, 3, memory)

    nodes = [node("w-live", 5, memory=62.4), node("w-killed", 31), node("w-stopped", 600, stopped=True)]
    monkeypatch.setattr(status_backoffice, "_load_workers", lambda: status_backoffice.worker_rows(nodes, now, 30))
    return nats


@pytest.mark.http
def test_status_panel_shows_a_card_per_figure_and_marks_the_problems(status_screen) -> None:
    screen = MateuTest(status_backoffice).open("/status", _identity())
    cards = _cards(screen)

    values = {title: card["value"] for title, card in cards.items()}
    assert values == {
        "Clips listos": "1", "Pendientes": "1", "Procesando": "0", "Fallidos": "1",
        "Espacio ocupado": "3,0 GB",
        "Flujos en curso": "2", "Flujos muertos": "1", "Mensajes sin publicar": "3", "Trabajos en cola": "4",
        "Workers activos": "1 de 3", "Usuarios": "2",
    }
    alerts = {title for title, card in cards.items() if card.get("trend") == "down"}
    # A failed clip, a dead flow, a fallen worker and no super admin; the rest are fine.
    assert alerts == {"Fallidos", "Flujos muertos", "Workers activos", "Usuarios"}
    assert cards["Espacio ocupado"]["description"] == "Quedan 50,0 GB · 1 sin medir"
    # The workers are listed right below, so their card leads nowhere (B-134).
    assert not cards["Workers activos"].get("actionId")
    assert screen.shows("Roto") and screen.shows("ana") and screen.shows("w-killed") and screen.shows("Caído") and screen.shows("62 %")

    status_screen["up"] = False
    refreshed = screen.button("Refrescar").press()
    assert _cards(refreshed)["Trabajos en cola"]["value"] == "NATS no responde"
    assert _cards(refreshed)["Trabajos en cola"].get("trend") == "down"


@pytest.mark.http
@pytest.mark.parametrize(
    ("action", "route"),
    [
        ("openFailedVideos", "/videos?status=FAILED"),
        ("openDeadFlows", "/dead-flows"),
        ("openFlows", "/flows"),
        ("openUsers", "/users"),
    ],
)
def test_each_status_card_leads_to_its_screen(status_screen, action, route) -> None:
    screen = MateuTest(status_backoffice).open("/status", _identity())

    assert any(action == card.get("actionId") for card in _cards(screen).values())
    after = screen.run(action)
    assert [command.data for command in after.commands if command.type == "NavigateTo"] == [route]


@pytest.mark.unit
def test_status_cards_without_problems_carry_no_alert() -> None:
    from app.modules.accounts.application.overview import AccountsOverview

    overview = status_backoffice.InstanceOverview(
        accounts=AccountsOverview(total_users=1, active_users=1, has_super_admin=True),
        clips={status: 0 for status in VideoProcessingStatus},
        recent_failures=[],
        storage=StorageUse(0, 0, 1024),
    )
    messaging = status_backoffice.MessagingOverview(running_flows=0, dead_flows=0, unpublished=0, queued_jobs=0)
    workers = [status_backoffice.WorkerNodeRow(node="w", state="Activo")]

    cards = status_backoffice.build_cards(overview, messaging, workers)

    assert [name for name, card in cards.items() if card.trend] == []
    # No worker at all is a problem too: nothing would process the clips.
    assert status_backoffice.build_cards(overview, messaging, [])["workers"].trend_label == "Revisar"


@pytest.mark.http
def test_menu_has_the_audit_screen_and_the_status_home(quiet_status_panel) -> None:
    from app.bootstrap.backoffice.shell import build_shell
    from app.modules.accounts.entrypoints import backoffice as accounts_backoffice

    shell = MateuTest(build_shell([]), accounts_backoffice, audit_backoffice, status_backoffice).open("/", _identity())

    # Grouped by topic with «Estado» first (B-138); the settings group is empty here.
    assert shell.menu == [
        "Estado",
        "Contenido > Vídeos", "Contenido > Comentarios", "Contenido > Reglas de acceso", "Contenido > Enlaces temporales",
        "Usuarios > Usuarios", "Usuarios > Sesiones",
        "Operación > Flujos", "Operación > Flujos muertos", "Operación > Tareas programadas",
        "Operación > Auditoría",
    ]
