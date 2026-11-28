"""``GET /admin/dashboard`` keeps its contract without RQ (step 1.8b)."""

from uuid import UUID

import pytest

from app.modules.admin.infrastructure.read_model import DashboardSources, SqlAlchemyAdminReadModel
from app.modules.media.infrastructure.repository import SqlAlchemyMediaProcessingRepository
from app.modules.media.infrastructure.worker_events import SqlAlchemyWorkerEventLog
from tests.db.test_unit_of_work import _upload


def _sources(**changes) -> DashboardSources:
    values = dict(
        queued_jobs=lambda: 4, dead_processing_flows=lambda: 2, running_supervisors=lambda: 1, redis_problem=lambda: None
    )
    values.update(changes)
    return DashboardSources(**values)


def _nats_down() -> int:
    raise TimeoutError("nats down")


@pytest.mark.db
def test_the_dashboard_reads_the_orchestrator_nats_and_the_heartbeats(session, owner) -> None:
    clip = _upload(session, UUID(owner.id))
    SqlAlchemyMediaProcessingRepository(session).mark_processing(clip.id)
    session.commit()

    dashboard = SqlAlchemyAdminReadModel(session, _sources(), SqlAlchemyWorkerEventLog(session)).dashboard()

    totals = dashboard.totals
    assert (totals.processing, totals.queued_jobs, totals.active_jobs, totals.failed_jobs) == (1, 4, 1, 2)
    services = {service.name: (service.status, service.detail) for service in dashboard.services}
    assert services["Redis"] == ("ok", "Healthy")
    assert services["Worker"] == ("ok", "1 supervisors, 4 queued, 2 dead flows")


@pytest.mark.db
@pytest.mark.parametrize(
    ("changes", "worker", "redis"),
    [
        ({"queued_jobs": _nats_down}, ("warning", "NATS unavailable (TimeoutError)"), ("ok", "Healthy")),
        ({"running_supervisors": lambda: 0}, ("warning", "No supervisor running"), ("ok", "Healthy")),
        ({"redis_problem": lambda: "ConnectionError"}, ("ok", "1 supervisors, 4 queued, 2 dead flows"), ("down", "ConnectionError")),
    ],
)
def test_a_missing_piece_shows_in_its_service_and_leaves_the_rest(session, changes, worker, redis) -> None:
    dashboard = SqlAlchemyAdminReadModel(session, _sources(**changes), SqlAlchemyWorkerEventLog(session)).dashboard()

    services = {service.name: (service.status, service.detail) for service in dashboard.services}
    assert (services["Worker"], services["Redis"]) == (worker, redis)
    assert dashboard.totals.queued_jobs == (0 if "queued_jobs" in changes else 4)
