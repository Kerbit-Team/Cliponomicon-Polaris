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
from app.modules.media.public import VideoProcessingStatus
from app.modules.videos.application.list_videos import ListVideos
from app.shared.domain.audit import AuditRecord
from app.shared.domain.workers import WorkerNode
from app.shared.entrypoints import audit_backoffice
from tests.factories import make_user, make_video
from tests.fakes import open_access, FakeAuditTrail, FakeUserRepository, FakeVideoRepository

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


@pytest.mark.http
def test_status_panel_joins_the_figures_of_every_module(monkeypatch) -> None:
    owner = make_user(username="ana")
    videos = FakeVideoRepository(
        [
            make_video(owner_id=owner.id, owner_username="ana", title="Roto", processing_status=VideoProcessingStatus.FAILED),
            make_video(owner_id=owner.id, owner_username="ana", title="Bien", processing_status=VideoProcessingStatus.READY),
            make_video(owner_id=owner.id, owner_username="ana", title="Espera"),
        ]
    )
    users = FakeUserRepository([owner, ADMIN])

    def load(actor):
        return status_backoffice.gather_overview(actor, users, ListVideos(videos, open_access()))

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

    screen = MateuTest(status_backoffice).open("/status", _identity())

    names = ("totalUsers", "hasSuperAdmin", "pending", "ready", "failed")
    assert {name: screen.field(name).value for name in names} == {
        "totalUsers": 2, "hasSuperAdmin": False, "pending": 1, "ready": 1, "failed": 1,
    }
    assert not {"redis", "workers", "queuedJobs", "failedJobs"} & set(screen.state)  # «Cola» left with RQ (1.8b)
    assert [row["title"] for row in screen.state["recentFailures"]] == ["Roto"]

    names = ("runningFlows", "deadFlows", "unpublished", "queuedOrders")
    assert {name: screen.field(name).value for name in names} == {
        "runningFlows": 2, "deadFlows": 1, "unpublished": 3, "queuedOrders": "4",
    }

    workers = screen.state["workerNodes"]
    assert [(row["node"], row["state"], row["memory"]) for row in workers] == [
        ("w-live", "Activo", "62 %"), ("w-killed", "Caído", "—"), ("w-stopped", "Parado", "—"),
    ]
    assert (workers[0]["busy"], workers[0]["processes"], workers[0]["maxProcesses"]) == (1, 2, 3)
    assert workers[0]["lastSeen"] == "2026-11-27 09:59:55"

    nats["up"] = False
    refreshed = next(button for button in screen.buttons if button.label == "Refrescar").press()
    assert refreshed.field("queuedOrders").value == "NATS no responde"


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
        "Operación > Eventos del worker", "Operación > Auditoría",
    ]
