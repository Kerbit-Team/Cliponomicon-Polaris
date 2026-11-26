"""Backoffice screens «Cola» and «Eventos del worker» (step 1.3c-3), driven with Mateu's test client."""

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
from app.modules.media.public import (
    ClearFailedJobs,
    DeleteQueueJob,
    GetWorkerEvent,
    ListQueueJobs,
    ListWorkerEvents,
    QueueJob,
    RequeueQueueJob,
    WorkerEvent,
)
from tests.factories import make_user
from tests.fakes import FakeAuditLog, FakeProcessingQueueAdmin, FakeUnitOfWork, FakeWorkerEventLog

VIDEO_ID = str(uuid4())
NOW = datetime(2026, 11, 26, 12, 0)


@pytest.fixture
def screens(monkeypatch):
    queue = FakeProcessingQueueAdmin(
        [
            QueueJob("job-failed", VIDEO_ID, "failed", 3, NOW),
            QueueJob("job-queued", VIDEO_ID, "queued", 0, NOW),
            QueueJob("orphan", "-", "failed", 1, None),
        ]
    )
    events = FakeWorkerEventLog(
        [
            WorkerEvent("e1", "video.processing.failed", "error", "FFmpeg exploded", uuid4(), "job-failed",
                        "jaimito_worker", {"attempt": 3}, NOW),
            WorkerEvent("e2", "video.processing.ready", "info", "Ready", None, None, "jaimito_worker", None,
                        NOW - timedelta(minutes=1)),
        ]
    )
    audit, uow = FakeAuditLog(), FakeUnitOfWork()

    @contextmanager
    def services():
        yield SimpleNamespace(
            list_queue_jobs=ListQueueJobs(queue),
            requeue_queue_job=RequeueQueueJob(queue, events, uow, audit),
            delete_queue_job=DeleteQueueJob(queue, uow, audit),
            clear_failed_jobs=ClearFailedJobs(queue, uow, audit),
            list_worker_events=ListWorkerEvents(events),
            get_worker_event=GetWorkerEvent(events),
        )

    monkeypatch.setattr(media_backoffice, "_open_media_operations", services)
    mateu = MateuTest(media_backoffice)
    users = {"root": make_user(username="root", role=UserRole.SUPER_ADMIN), "boss": make_user(username="boss", role=UserRole.ADMIN)}

    def open_as(name: str, route: str):
        user = users[name]
        return mateu.open(route, Identity(roles=(user.role.value,), name=user.username, claims={"sub": str(user.id)}))

    return SimpleNamespace(open_as=open_as, queue=queue, events=events, audit=audit)


def ids(screen, column: str = "id") -> list[str]:
    return [row[column] for row in screen.listing().rows]


def row_of(screen, value: str, column: str = "id"):
    return next(row for row in screen.listing().rows if row[column] == value)


def press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


@pytest.mark.http
@pytest.mark.parametrize("route", ["queue", "worker-events"])
def test_screens_are_refused_to_regular_users(app, client, route) -> None:
    ana = make_user(username="ana")
    app.state.backoffice_user_resolver = lambda token: ana
    client.cookies.set(SESSION_COOKIE, "token-ana", path="/backoffice")

    response = client.post(f"/backoffice/mateu/v3/sync/{route}", json={"route": route, "actionId": "", "componentState": {}})

    assert response.status_code == 403


@pytest.mark.http
def test_queue_lists_and_filters_jobs(screens) -> None:
    screen = screens.open_as("boss", "/queue")

    assert set(ids(screen)) == {"job-failed", "job-queued", "orphan"}
    assert row_of(screen, "job-failed")["status"] == "Fallido"
    assert set(ids(screens.open_as("boss", "/queue").listing().filter("status", "QUEUED"))) == {"job-queued"}


@pytest.mark.http
def test_admin_cannot_act_on_the_queue(screens) -> None:
    screen = screens.open_as("boss", "/queue")
    row_of(screen, "job-failed").select()

    assert press(screen, "Reencolar").last_message.text == "Solo un super admin puede reencolar trabajos."
    assert press(screens.open_as("boss", "/queue"), "Vaciar fallidos").last_message.text == (
        "Solo un super admin puede vaciar los trabajos fallidos."
    )
    assert screens.queue.requeued == [] and len(screens.queue.jobs()) == 3 and screens.audit.entries == []


@pytest.mark.http
def test_super_admin_requeues_and_reports_what_could_not_be_requeued(screens) -> None:
    screen = screens.open_as("root", "/queue")
    row_of(screen, "job-failed").select()

    assert press(screen, "Reencolar").last_message.text == "Reencolados: 1."
    assert screens.queue.requeued == ["job-failed"]

    screen = screens.open_as("root", "/queue")
    row_of(screen, "orphan").select()
    assert press(screen, "Reencolar").last_message.text.startswith("Reencolados: 0. No se pudieron reencolar")
    assert [(e.action, e.result) for e in screens.audit.entries] == [
        ("queue.job.requeue", "success"), ("queue.job.requeue", "failed")
    ]


@pytest.mark.http
def test_super_admin_deletes_and_clears_failed_jobs(screens) -> None:
    screen = screens.open_as("root", "/queue")
    row_of(screen, "job-queued").select()
    press(screen, "Delete")

    result = press(screens.open_as("root", "/queue"), "Vaciar fallidos")

    assert result.last_message.text == "Trabajos fallidos borrados: 2."
    assert screens.queue.jobs() == []
    assert [e.action for e in screens.audit.entries] == ["queue.job.delete", "queue.failed_jobs.clear"]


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
def test_bulk_queue_actions_do_not_bubble_in_the_served_payload(app, client, monkeypatch, screens) -> None:
    """B-121: with ``bubble`` the web client loses the click; MateuTest does not show it."""
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    app.state.backoffice_user_resolver = lambda token: root
    client.cookies.set(SESSION_COOKIE, "token-root", path="/backoffice")

    response = client.post("/backoffice/mateu/v3/sync/queue", json={"route": "queue", "actionId": "", "componentState": {}})

    actions = {action["id"]: action for action in response.json()["fragments"][0]["component"]["actions"]}
    assert actions["action-on-row-requeue"]["bubble"] is False
    assert actions["action-on-row-clearFailed"]["bubble"] is False
    assert actions["action-on-row-clearFailed"]["rowsSelectedRequired"] is False


@pytest.mark.http
def test_menu_has_the_queue_and_worker_events_screens(quiet_status_panel) -> None:
    from app.bootstrap.backoffice import status as status_backoffice
    from app.bootstrap.backoffice.shell import build_shell
    from app.modules.accounts.entrypoints import backoffice as accounts_backoffice

    shell = MateuTest(build_shell([]), status_backoffice, accounts_backoffice, media_backoffice).open("/", Identity(roles=("admin",), name="boss", claims={"sub": "00000000-0000-0000-0000-000000000001"}))

    assert {"Cola", "Eventos del worker"} <= set(shell.menu)
