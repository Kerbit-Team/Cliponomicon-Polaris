"""Backoffice screen «Eventos del worker» (step 1.3c-3; «Cola» left with RQ in the 1.8b), with Mateu's test client."""

from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity

from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from app.modules.accounts.domain.user import UserRole
from app.modules.media.entrypoints import backoffice as media_backoffice
from app.modules.media.public import GetWorkerEvent, ListWorkerEvents, WorkerEvent
from tests.factories import make_user
from tests.fakes import FakeWorkerEventLog

NOW = datetime(2026, 11, 26, 12, 0)


@pytest.fixture
def screens(monkeypatch):
    events = FakeWorkerEventLog(
        [
            WorkerEvent("e1", "video.processing.failed", "error", "FFmpeg exploded", uuid4(), "job-failed",
                        "jaimito_worker", {"attempt": 3}, NOW),
            WorkerEvent("e2", "video.processing.ready", "info", "Ready", None, None, "jaimito_worker", None,
                        NOW - timedelta(minutes=1)),
        ]
    )
    @contextmanager
    def services():
        yield SimpleNamespace(
            list_worker_events=ListWorkerEvents(events),
            get_worker_event=GetWorkerEvent(events),
        )

    monkeypatch.setattr(media_backoffice, "_open_media_operations", services)
    mateu = MateuTest(media_backoffice)
    users = {"root": make_user(username="root", role=UserRole.SUPER_ADMIN), "boss": make_user(username="boss", role=UserRole.ADMIN)}

    def open_as(name: str, route: str):
        user = users[name]
        return mateu.open(route, Identity(roles=(user.role.value,), name=user.username, claims={"sub": str(user.id)}))

    return SimpleNamespace(open_as=open_as, events=events)


def ids(screen, column: str = "id") -> list[str]:
    return [row[column] for row in screen.listing().rows]


def row_of(screen, value: str, column: str = "id"):
    return next(row for row in screen.listing().rows if row[column] == value)


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


@pytest.mark.http
def test_worker_events_are_refused_to_regular_users(app, client) -> None:
    route = "worker-events"
    ana = make_user(username="ana")
    app.state.backoffice_user_resolver = lambda token: ana
    client.cookies.set(SESSION_COOKIE, "token-ana", path="/backoffice")

    response = client.post(f"/backoffice/mateu/v3/sync/{route}", json={"route": route, "actionId": "", "componentState": {}})

    assert response.status_code == 403


@pytest.mark.http
def test_worker_events_list_search_filter_and_detail(screens) -> None:
    screen = screens.open_as("boss", "/worker-events")

    assert ids(screen) == ["e1", "e2"]
    assert row_of(screen, "e1")["level"] == "Error"
    assert ids(screens.open_as("boss", "/worker-events").listing().filter("level", "INFO")) == ["e2"]
    assert ids(screens.open_as("boss", "/worker-events").listing().search("ffmpeg")) == ["e1"]

    detail = row_of(screens.open_as("boss", "/worker-events"), "e1").open()
    assert detail.field("eventType").value == "video.processing.failed"
    assert '"attempt": 3' in detail.field("metadata").value


@pytest.mark.http
def test_menu_has_worker_events_and_no_longer_the_queue(quiet_status_panel) -> None:
    from app.bootstrap.backoffice import status as status_backoffice
    from app.bootstrap.backoffice.shell import build_shell
    from app.modules.accounts.entrypoints import backoffice as accounts_backoffice

    shell = MateuTest(build_shell([]), status_backoffice, accounts_backoffice, media_backoffice).open("/", Identity(roles=("admin",), name="boss", claims={"sub": "00000000-0000-0000-0000-000000000001"}))

    assert "Operación > Eventos del worker" in shell.menu and not any(item.endswith("Cola") for item in shell.menu)
