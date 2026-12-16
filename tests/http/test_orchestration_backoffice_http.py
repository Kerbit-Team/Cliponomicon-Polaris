from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from app.modules.orchestration.application.operations import FlowPage
from app.modules.orchestration.entrypoints import backoffice as orchestration_backoffice
from tests.factories import make_user

SCREENS = {
    "flows": ["action-on-row-cancel"],
    "dead-flows": ["action-on-row-retry", "action-on-row-discard"],
    "scheduled-tasks": ["action-on-row-runNow"],
}


@pytest.fixture
def empty_services(monkeypatch):
    @contextmanager
    def services():
        yield SimpleNamespace(
            list_flows=SimpleNamespace(execute=lambda **_: FlowPage(items=[], total=0)),
            list_tasks=SimpleNamespace(execute=lambda: []),
        )

    monkeypatch.setattr(orchestration_backoffice, "_open_services", services)
    monkeypatch.setattr(orchestration_backoffice, "_timezone", lambda: "UTC")


def _sync(client, route: str):
    return client.post(f"/backoffice/mateu/v3/sync/{route}", json={"route": route, "actionId": "", "componentState": {}})


@pytest.mark.http
@pytest.mark.parametrize("route", sorted(SCREENS))
def test_orchestration_screens_are_refused_without_an_admin_session(app, client, empty_services, route) -> None:
    ana = make_user(username="ana")
    app.state.backoffice_user_resolver = lambda token: ana
    client.cookies.set(SESSION_COOKIE, "token-ana", path="/backoffice")

    assert _sync(client, route).status_code == 403


@pytest.mark.http
@pytest.mark.parametrize(("route", "action_ids"), sorted(SCREENS.items()))
def test_orchestration_bulk_actions_work_in_the_served_payload(
    app, client, empty_services, route, action_ids
) -> None:
    """What MateuTest does not show: ``bubble`` loses the click (B-121), and without checkboxes no row can be selected."""
    root = make_user(username="root", role=UserRole.SUPER_ADMIN)
    app.state.backoffice_user_resolver = lambda token: root
    client.cookies.set(SESSION_COOKIE, "token-root", path="/backoffice")

    response = _sync(client, route)

    assert response.status_code == 200
    assert '"rowsSelectionEnabled": true' in response.text
    actions = {action["id"]: action for action in response.json()["fragments"][0]["component"]["actions"]}
    for action_id in action_ids:
        assert actions[action_id]["bubble"] is False
