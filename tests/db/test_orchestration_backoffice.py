
import pytest
from mateu_ui.testing import MateuTest
from mateu_ui.uidl import Identity
from sqlalchemy import select

from app.modules.orchestration.domain.model import FlowStatus
from app.modules.orchestration.entrypoints import backoffice as orchestration_backoffice
from app.modules.orchestration.infrastructure.repository import SqlAlchemyFlowRepository, SqlAlchemyScheduleRepository
from app.modules.orchestration.wiring import build_orchestrator, open_orchestration_services
from app.shared.domain.events import Envelope
from app.shared.domain.jobs import JobFailed
from app.shared.infrastructure.audit import AuditEntryModel
from app.shared.infrastructure.messaging.outbox import OutboxMessageModel

PURGE = "orchestration.flows.purge"


@pytest.fixture
def screens(session_factory, owner, monkeypatch):
    monkeypatch.setattr(orchestration_backoffice, "_open_services", lambda: open_orchestration_services(session_factory))
    mateu = MateuTest(orchestration_backoffice)

    def open_as(route: str, role: str = "super_admin"):
        return mateu.open(route, Identity(roles=(role,), name="root", claims={"sub": str(owner.id)}))

    return open_as


def _start(session_factory, *, dead: bool = False) -> str:
    with session_factory() as session:
        engine = build_orchestrator(session)
        flow = engine.start(PURGE, {}, correlation_id="chain-bo")
        if dead:
            job = flow.steps[0].job_id
            failure = JobFailed(job_id=job, job_type=PURGE, error="disk full", permanent=True)
            engine.handle(Envelope.wrap(failure, correlation_id="chain-bo"))
        session.commit()
        return flow.id


def _status(session_factory, flow_id: str) -> FlowStatus:
    with session_factory() as session:
        return SqlAlchemyFlowRepository(session).get(flow_id).status


def _press(screen, label: str):
    return next(button for button in screen.buttons if button.label == label).press()


@pytest.mark.db
def test_the_flows_screen_lists_filters_and_shows_the_steps(session_factory, screens):
    running = _start(session_factory)
    dead = _start(session_factory, dead=True)
    screen = screens("/flows")

    rows = screen.listing().rows
    assert {row["id"] for row in rows} == {running, dead}
    assert {row["status"] for row in rows} == {"En curso", "Muerto"}

    filtered = screen.listing().filter("status", "dead")
    assert [row["id"] for row in filtered.listing().rows] == [dead]

    detail = screen.navigate(f"/flows/{dead}")
    assert detail.field("status").value == "Muerto"
    [step] = detail.state["steps"]
    assert (step["name"], step["status"], step["error"]) == ("purge", "Muerto", "disk full")


@pytest.mark.db
def test_a_super_admin_cancels_a_running_flow_and_it_is_audited(session_factory, screens, read):
    flow_id = _start(session_factory)
    screen = screens("/flows")
    screen.listing().row(flow_id).select()

    result = _press(screen, "Cancelar")

    assert result.last_message.text == "Cancelados: 1."
    assert _status(session_factory, flow_id) == FlowStatus.CANCELLED
    assert [(row.action, row.entity_id) for row in read(select(AuditEntryModel))] == [("flow.cancel", flow_id)]


@pytest.mark.db
def test_dead_flows_are_retried_or_discarded(session_factory, screens, read):
    first, second = _start(session_factory, dead=True), _start(session_factory, dead=True)
    _start(session_factory)  # running: not on this screen
    screen = screens("/dead-flows")
    assert {row["id"] for row in screen.listing().rows} == {first, second}
    assert {row["error"] for row in screen.listing().rows} == {"disk full"}

    screen.listing().row(first).select()
    _press(screen, "Reintentar")
    screen = screens("/dead-flows")
    screen.listing().row(second).select()
    _press(screen, "Descartar")

    assert (_status(session_factory, first), _status(session_factory, second)) == (
        FlowStatus.RUNNING,
        FlowStatus.DISCARDED,
    )
    assert sorted(row.action for row in read(select(AuditEntryModel))) == ["flow.discard", "flow.retry"]
    retried_orders = [row for row in read(select(OutboxMessageModel)) if row.message_type == PURGE]
    assert len(retried_orders) == 4  # three first orders and the retry


@pytest.mark.db
def test_an_action_on_a_flow_whose_state_changed_says_so(session_factory, screens):
    flow_id = _start(session_factory)
    screen = screens("/flows")
    screen.listing().row(flow_id).select()
    with session_factory() as session:
        build_orchestrator(session).cancel(flow_id)
        session.commit()

    result = _press(screen, "Cancelar")

    assert result.last_message.is_error and "su estado cambió" in result.last_message.text


@pytest.mark.db
def test_admins_see_flows_but_only_super_admins_act(session_factory, screens):
    flow_id = _start(session_factory)
    screen = screens("/flows", role="admin")
    assert [row["id"] for row in screen.listing().rows] == [flow_id]
    screen.listing().row(flow_id).select()

    result = _press(screen, "Cancelar")

    assert result.last_message.is_error
    assert _status(session_factory, flow_id) == FlowStatus.RUNNING


@pytest.mark.db
def test_the_tasks_screen_shows_when_each_task_runs_and_runs_it_now(session_factory, screens, read):
    screen = screens("/scheduled-tasks")
    rows = {row["id"]: row for row in screen.listing().rows}
    assert set(rows) == {PURGE, "accounts.sessions.purge", "access.links.purge", "clippers.profiles.rebuild", "discovery.carousel.daily",
                         "backups.database", "backups.videos"}
    row = rows[PURGE]
    assert (row["id"], row["title"], row["when"], row["missed"], row["result"]) == (
        PURGE,
        "Purga de flujos antiguos",
        "Cada día a las 03:30 (Europe/Madrid)",
        "Lanzar al iniciar",
        "Nunca se ha ejecutado",
    )

    screen.listing().row(PURGE).select()
    result = _press(screen, "Lanzar ahora")

    assert result.last_message.text.startswith("Tareas lanzadas: 1.")
    row = {row["id"]: row for row in screens("/scheduled-tasks").listing().rows}[PURGE]
    assert row["result"] == "En curso" and row["lastRun"]
    assert [entry.action for entry in read(select(AuditEntryModel))] == ["schedule.run_now"]


@pytest.mark.db
def test_a_super_admin_changes_a_task_to_every_six_hours(session_factory, screens, read):
    screen = screens("/scheduled-tasks")

    editor = screen.listing().row(PURGE).open()
    assert editor.field("current").value == "Cada día a las 03:30"
    editor.field("frequency").set("every_hours")
    editor.field("minute").set(15)
    editor.field("everyHours").set(6)
    editor.field("missed").set("skip")
    _press(editor, "Save")

    with session_factory() as session:
        schedule = SqlAlchemyScheduleRepository(session).get(PURGE)
    assert (schedule.cron, schedule.missed.value) == ("15 */6 * * *", "skip")
    assert [entry.action for entry in read(select(AuditEntryModel))] == ["schedule.change"]
