"""The old ``/admin`` router is gone (step 1.10): its work is done by the backoffice screens."""

import pytest


@pytest.mark.http
@pytest.mark.parametrize("path", ["/admin/dashboard", "/admin/videos", "/admin/users", "/admin/audit", "/admin/config"])
def test_admin_routes_answer_404(client, path) -> None:
    assert client.get(path).status_code == 404
