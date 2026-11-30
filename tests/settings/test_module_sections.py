import pytest
from pydantic import ValidationError

from app.modules.accounts.public import CorsSettings, OidcSettings
from app.modules.media.public import UploadSettings
from app.modules.notifications.public import DiscordSettings
from app.modules.steam.public import SteamSettings


@pytest.mark.unit
def test_upload_limits_are_optional_on_each_side() -> None:
    assert UploadSettings(min_size_mb=None, max_size_mb=None).max_size_bytes is None
    only_minimum = UploadSettings(min_size_mb=2, max_size_mb=None, min_duration_seconds=5, max_duration_seconds=None)
    assert only_minimum.min_size_bytes == 2 * 1024 * 1024
    assert UploadSettings(min_size_mb=1, max_size_mb=1).max_size_bytes == 1024 * 1024


@pytest.mark.unit
@pytest.mark.parametrize(
    "values",
    [
        {"min_size_mb": 10, "max_size_mb": 5},
        {"min_duration_seconds": 60, "max_duration_seconds": 30},
        {"max_size_mb": 0},
        {"allowed_mime_types": ["image/png"]},
        {"allowed_mime_types": []},
    ],
)
def test_invalid_upload_limits_are_rejected(values) -> None:
    with pytest.raises(ValidationError):
        UploadSettings(**values)


@pytest.mark.unit
def test_cors_origins_are_cleaned_and_checked() -> None:
    assert CorsSettings(allowed_origins=[" https://app.example.com/ ", ""]).allowed_origins == ["https://app.example.com"]
    with pytest.raises(ValidationError):
        CorsSettings(allowed_origins=["app.example.com"])


@pytest.mark.unit
def test_oidc_new_accounts_can_never_be_super_admin() -> None:
    with pytest.raises(ValidationError):
        OidcSettings(default_role="super_admin")


@pytest.mark.unit
def test_urls_must_be_http() -> None:
    with pytest.raises(ValidationError):
        SteamSettings(steam_web_api_base_url="ftp://steam.example.com")
    with pytest.raises(ValidationError):
        DiscordSettings(public_clip_base_url="clips.example.com")


@pytest.mark.unit
def test_the_frontend_clip_page_needs_the_clip_id() -> None:
    with pytest.raises(ValidationError):
        DiscordSettings(frontend_clip_url="https://front.example.com/clips")
    assert DiscordSettings(frontend_clip_url="https://front.example.com/clips/{id}").frontend_clip_url


# Vaadin drew a number as a box of fixed width (about 190 px) that cut a longer title (B-113); Primer wraps it,
# but the titles stay short.
NUMBER_TITLE_LIMIT = 23  # measured in the browser: «Con «Recuérdame» (días)» still fits


@pytest.mark.http
def test_number_settings_have_titles_that_fit_their_box(app) -> None:
    from typing import get_args

    from app.modules.settings.wiring import section_registry

    too_long = []
    for section in section_registry.all():
        for name, field in section.model_fields.items():
            types = [arg for arg in (get_args(field.annotation) or (field.annotation,)) if arg is not type(None)]
            if types and types[0] in (int, float) and len(field.title or name) > NUMBER_TITLE_LIMIT:
                too_long.append(f"{section.__name__}.{name}: {field.title}")

    assert too_long == [], "shorten the title and move the rest to the description"
