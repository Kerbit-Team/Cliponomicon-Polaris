
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mateu_ui.fastapi import add_mateu
from mateu_ui.uidl import Identity
from pydantic import SecretStr
from sqlalchemy import select

from app.bootstrap.cli import generate_key
from app.modules.accounts.domain.user import UserRole
from app.modules.accounts.entrypoints.backoffice_auth import SESSION_COOKIE
from app.modules.interactions.public import InteractionsSettings
from app.modules.settings.entrypoints import backoffice as settings_backoffice
from app.modules.settings.infrastructure.cipher import FernetSecretCipher
from app.modules.settings.infrastructure.models import SettingChangeModel, SettingValueModel
from app.modules.settings.infrastructure.repository import SqlAlchemySettingsRepository
from app.modules.settings.public import Field, SettingsSection, read_settings
from app.modules.settings.wiring import open_settings_services, settings_store
from tests.fakes import FakeUserRepository

ROUTE = "settings/interactions"
HISTORY = "settings/interactions/history"


@pytest.fixture
def backoffice(app, client, user_factory, session_factory, monkeypatch):
    users = FakeUserRepository(
        [
            user_factory(username="root", role=UserRole.SUPER_ADMIN),
            user_factory(username="boss", role=UserRole.ADMIN),
        ]
    )
    app.state.backoffice_user_resolver = lambda token: users.get_by_username(token.removeprefix("token-"))

    def load():
        with session_factory() as session:
            return SqlAlchemySettingsRepository(session).list_values()

    monkeypatch.setattr(settings_store, "_loader", load)
    key = generate_key()
    monkeypatch.setattr("app.modules.settings.wiring.settings.encryption_key", key)
    monkeypatch.setattr(settings_store, "_cipher_factory", lambda: FernetSecretCipher(key))
    settings_store.invalidate()
    monkeypatch.setattr(
        settings_backoffice, "_open_settings_services", lambda: open_settings_services(session_factory)
    )

    def sync(
        action: str = "",
        *,
        as_user: str = "root",
        state: dict | None = None,
        parameters: dict | None = None,
        route: str = ROUTE,
    ):
        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE, f"token-{as_user}", path="/backoffice")
        body = {"route": route, "actionId": action, "componentState": state or {}}
        if parameters:
            body["parameters"] = parameters
        return client.post(f"/backoffice/mateu/v3/sync/{route}", json=body)

    return sync


def state_of(response) -> dict:
    return response.json()["fragments"][0]["state"]


@pytest.mark.db
def test_admins_who_are_not_super_admin_cannot_see_settings(backoffice) -> None:
    assert backoffice(as_user="boss").status_code == 403
    assert backoffice(as_user="boss", route=HISTORY).status_code == 403


@pytest.mark.db
def test_super_admin_sees_current_values(backoffice) -> None:
    response = backoffice()

    assert response.status_code == 200
    assert state_of(response)["maxReactionsPerUser"] == 2
    assert "Máximo de reacciones por usuario" in response.text


@pytest.mark.db
def test_saving_applies_at_once_to_the_code_that_reads_it(backoffice, read) -> None:
    response = backoffice("save", state={"maxReactionsPerUser": 5})

    assert response.status_code == 200
    assert "Cambios guardados" in response.text
    assert read_settings(InteractionsSettings).max_reactions_per_user == 5
    [change] = read(select(SettingChangeModel))
    assert change.changed_by_name == "root"
    assert change.changed_by_id is not None
    assert state_of(backoffice(route=HISTORY))["history"][0]["after"] == "5"


@pytest.mark.db
def test_invalid_value_shows_an_error_and_saves_nothing(backoffice, read) -> None:
    response = backoffice("save", state={"maxReactionsPerUser": 50})

    assert response.status_code == 200
    assert "Revisa estos valores" in response.text
    assert read(select(SettingValueModel)) == []
    assert read_settings(InteractionsSettings).max_reactions_per_user == 2


@pytest.mark.db
def test_restore_from_history(backoffice, read) -> None:
    backoffice("save", state={"maxReactionsPerUser": 5})
    row = state_of(backoffice(route=HISTORY))["history"][0]

    selected = backoffice("selectChange", parameters={"_clickedRow": row}, route=HISTORY)
    assert state_of(selected)["selectedChange"] == row["id"]

    restored = backoffice("restore", state={"selectedChange": row["id"]}, route=HISTORY)
    assert "Valor restaurado" in restored.text
    assert read_settings(InteractionsSettings).max_reactions_per_user == 2
    assert read(select(SettingValueModel)) == []


@pytest.mark.db
def test_restore_without_selection_warns(backoffice) -> None:
    assert "Elige antes un cambio" in backoffice("restore", route=HISTORY).text


@pytest.mark.db
def test_history_screen_is_read_only(backoffice) -> None:
    assert '"readOnly":true' in backoffice(route=HISTORY).text.replace(" ", "")


class SecretDemoSettings(SettingsSection):
    section_key = "secret-demo"
    section_title = "Secreto"

    token: SecretStr | None = Field(None, title="Token", description="Clave de ejemplo.")


@pytest.mark.db
def test_secrets_are_never_sent_to_the_browser(session_factory, monkeypatch) -> None:
    from app.modules.settings.wiring import section_registry

    # A copy, so the demo section does not stay registered for other tests.
    monkeypatch.setattr(section_registry, "_sections", dict(section_registry._sections))
    section_registry.register(SecretDemoSettings)
    key = generate_key()
    cipher = FernetSecretCipher(key)
    monkeypatch.setattr("app.modules.settings.wiring.settings.encryption_key", key)
    monkeypatch.setattr(
        settings_store,
        "_loader",
        lambda: SqlAlchemySettingsRepository(session_factory()).list_values(),
    )
    monkeypatch.setattr(settings_store, "_cipher_factory", lambda: cipher)
    monkeypatch.setattr(
        settings_backoffice, "_open_settings_services", lambda: open_settings_services(session_factory)
    )

    app = FastAPI()

    @app.middleware("http")
    async def as_super_admin(request, call_next):
        request.state.mateu_identity = Identity(roles=("super_admin",), name="root", claims={})
        return await call_next(request)

    add_mateu(app, *settings_backoffice.build_section_views(SecretDemoSettings))
    client = TestClient(app)
    route = "settings/secret-demo"

    def sync(action="", state=None):
        return client.post(f"/mateu/v3/sync/{route}", json={"route": route, "actionId": action, "componentState": state or {}})

    assert state_of(sync())["tokenStatus"] == "Sin configurar"
    assert "Cambios guardados" in sync("save", {"token": "s3cr3t-value"}).text

    response = sync()
    assert state_of(response)["token"] == ""
    assert state_of(response)["tokenStatus"] == "Configurado"
    assert "s3cr3t-value" not in response.text
    assert read_settings(SecretDemoSettings).token.get_secret_value() == "s3cr3t-value"


@pytest.mark.db
def test_after_saving_the_page_reloads_inside_the_backoffice(backoffice) -> None:
    response = backoffice("save", state={"maxReactionsPerUser": 4})

    commands = [c for c in response.json().get("commands", []) if c.get("type") == "NavigateTo"]
    assert commands and commands[0]["data"] == "/backoffice/settings/interactions"


@pytest.mark.db
def test_oidc_form_handles_lists_drop_downs_empty_values_and_secrets(backoffice, read) -> None:
    from app.modules.accounts.public import OidcDefaultRole, OidcSettings

    route = "settings/oidc"
    shown = state_of(backoffice(route=route))
    assert shown["defaultRole"] in ("USER", "user")
    assert shown["allowedFrontendDomains"] == ""
    assert shown["clientSecretStatus"] == "Sin configurar"

    response = backoffice(
        "save",
        route=route,
        state={
            **shown,
            "enabled": True,
            "issuerUrl": "https://sso.example.com/realms/clips",
            "tokenEndpoint": "",
            "allowedFrontendDomains": "admin.example.com\n\n app.example.com ",
            "defaultRole": "ADMIN",
            "clientSecret": "oidc-secret",
        },
    )
    assert "Cambios guardados" in response.text, response.text

    config = read_settings(OidcSettings)
    assert config.enabled is True
    assert config.issuer_url == "https://sso.example.com/realms/clips"
    assert config.token_endpoint is None
    assert config.allowed_frontend_domains == ["admin.example.com", "app.example.com"]
    assert config.default_role is OidcDefaultRole.ADMIN
    assert config.client_secret.get_secret_value() == "oidc-secret"

    shown = backoffice(route=route)
    assert state_of(shown)["allowedFrontendDomains"] == "admin.example.com\napp.example.com"
    assert state_of(shown)["clientSecret"] == ""
    assert "oidc-secret" not in shown.text
    stored = {row.key: row for row in read(select(SettingValueModel))}
    assert stored["client_secret"].encrypted is True
    assert stored["default_role"].value == {"v": "admin"}


@pytest.mark.db
def test_the_access_section_shows_and_saves_the_link_durations(backoffice) -> None:
    from app.modules.access.wiring import AccessSettings

    shown = backoffice(route="settings/access")

    assert shown.status_code == 200 and "Duración máxima de un enlace (días)" in shown.text
    assert {key: state_of(shown)[key] for key in ("linkDefaultDays", "linkMaxDays", "linkRetentionDays")} == {
        "linkDefaultDays": 7, "linkMaxDays": 30, "linkRetentionDays": 30
    }
    saved = backoffice("save", route="settings/access", state={**state_of(shown), "linkMaxDays": 10})
    assert "Cambios guardados" in saved.text and read_settings(AccessSettings).link_max_days == 10
    refused = backoffice("save", route="settings/access", state={**state_of(shown), "linkMaxDays": 0})
    assert "Cambios guardados" not in refused.text and read_settings(AccessSettings).link_max_days == 10
