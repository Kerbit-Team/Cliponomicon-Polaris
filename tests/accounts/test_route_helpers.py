import pytest

from app.modules.accounts.entrypoints.user_routes import _fields_set
from app.modules.accounts.entrypoints.user_schemas import UserUpdateRequest


@pytest.mark.unit
def test_fields_set_returns_only_sent_fields() -> None:
    request = UserUpdateRequest(display_name=None, bio="new bio")

    assert _fields_set(request) == {"display_name", "bio"}

