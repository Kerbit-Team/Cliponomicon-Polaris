from enum import Enum

import pytest

from app.modules.accounts.public import CorsSettings, OidcDefaultRole, OidcSettings, SessionSettings
from app.modules.media.public import UploadSettings
from app.modules.settings.entrypoints.backoffice import build_section_views, field_adapter
from app.modules.settings.public import SettingsSection


@pytest.mark.unit
def test_lists_are_one_value_per_line() -> None:
    adapter = field_adapter(CorsSettings, "allowed_origins")

    assert adapter.view_type is str
    assert adapter.to_view(["https://a.example.com", "https://b.example.com"]) == "https://a.example.com\nhttps://b.example.com"
    assert adapter.from_view(" https://a.example.com \n\n https://b.example.com\n") == [
        "https://a.example.com",
        "https://b.example.com",
    ]
    assert adapter.from_view("") == []


@pytest.mark.unit
def test_enums_are_drop_downs() -> None:
    adapter = field_adapter(OidcSettings, "default_role")

    assert adapter.view_type is OidcDefaultRole
    assert adapter.from_view(OidcDefaultRole.ADMIN) is OidcDefaultRole.ADMIN


@pytest.mark.unit
def test_optional_fields_may_be_left_empty() -> None:
    number = field_adapter(UploadSettings, "max_size_mb")
    text = field_adapter(OidcSettings, "issuer_url")

    assert number.view_type == int | None
    assert number.from_view(None) is None
    assert text.from_view("") is None
    assert text.from_view("https://sso.example.com") == "https://sso.example.com"


@pytest.mark.unit
def test_plain_fields_are_unchanged() -> None:
    adapter = field_adapter(SessionSettings, "access_token_minutes")

    assert adapter.view_type is int
    assert adapter.from_view(30) == 30


class Color(Enum):
    RED = "red"


class UnsupportedSettings(SettingsSection):
    section_key = "unsupported"
    section_title = "No admitida"

    weights: dict[str, int] = {}


@pytest.mark.unit
def test_unsupported_types_fail_when_the_view_is_built() -> None:
    with pytest.raises(TypeError, match="weights"):
        build_section_views(UnsupportedSettings)
