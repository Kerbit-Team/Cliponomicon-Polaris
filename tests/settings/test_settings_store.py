import pytest
from pydantic import SecretStr

from app.modules.settings.application.errors import EncryptionKeyError
from app.modules.settings.application.store import SettingsStore
from app.modules.settings.domain.model import StoredValue
from app.modules.settings.infrastructure.cipher import FernetSecretCipher
from app.modules.settings.public import Field, SettingsSection
from app.bootstrap.cli import generate_key


class DemoSettings(SettingsSection):
    section_key = "demo"
    section_title = "Demo"

    limit: int = Field(2, ge=1, le=10)
    name: str = "x"
    token: SecretStr | None = None


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_store(rows, *, cipher=None, clock=None):
    calls = []

    def loader():
        calls.append(1)
        if isinstance(rows, Exception):
            raise rows
        return list(rows)

    store = SettingsStore(loader, lambda: cipher or FernetSecretCipher(generate_key()), clock=clock or Clock())
    return store, calls


@pytest.mark.unit
def test_defaults_when_nothing_is_stored() -> None:
    store, _ = make_store([])

    assert store.get(DemoSettings).limit == 2


@pytest.mark.unit
def test_stored_values_override_defaults_and_reads_do_not_reload() -> None:
    store, calls = make_store([StoredValue("demo", "limit", 5, False)])

    assert store.get(DemoSettings).limit == 5
    store.get(DemoSettings)
    store.get(DemoSettings)
    assert len(calls) == 1


@pytest.mark.unit
def test_reloads_after_refresh_interval_and_after_invalidate() -> None:
    rows = [StoredValue("demo", "limit", 5, False)]
    clock = Clock()
    store, calls = make_store(rows, clock=clock)
    store.get(DemoSettings)

    rows[0] = StoredValue("demo", "limit", 7, False)
    clock.now = 59
    assert store.get(DemoSettings).limit == 5
    clock.now = 61
    assert store.get(DemoSettings).limit == 7

    rows[0] = StoredValue("demo", "limit", 9, False)
    store.invalidate()
    assert store.get(DemoSettings).limit == 9
    assert len(calls) == 3


@pytest.mark.unit
def test_loader_failure_keeps_defaults_and_does_not_raise(caplog) -> None:
    store, _ = make_store(RuntimeError("database down"))

    assert store.get(DemoSettings).limit == 2
    assert "Could not load settings" in caplog.text


@pytest.mark.unit
def test_invalid_stored_value_falls_back_to_default_only_for_that_field(caplog) -> None:
    store, _ = make_store([StoredValue("demo", "limit", 99, False), StoredValue("demo", "name", "ok", False)])

    section = store.get(DemoSettings)

    assert section.limit == 2
    assert section.name == "ok"
    assert "no longer valid" in caplog.text


@pytest.mark.unit
def test_secrets_are_decrypted_in_memory() -> None:
    cipher = FernetSecretCipher(generate_key())
    store, _ = make_store([StoredValue("demo", "token", cipher.encrypt("s3cr3t"), True)], cipher=cipher)

    assert store.get(DemoSettings).token.get_secret_value() == "s3cr3t"


@pytest.mark.unit
def test_secret_from_another_key_falls_back_to_default(caplog) -> None:
    other = FernetSecretCipher(generate_key())
    store, _ = make_store([StoredValue("demo", "token", other.encrypt("s3cr3t"), True)])

    assert store.get(DemoSettings).token is None
    assert "Could not decrypt" in caplog.text
    assert "s3cr3t" not in caplog.text


@pytest.mark.unit
def test_cipher_round_trip_and_errors() -> None:
    cipher = FernetSecretCipher(generate_key())
    token = cipher.encrypt("s3cr3t")

    assert token != "s3cr3t"
    assert cipher.decrypt(token) == "s3cr3t"
    with pytest.raises(EncryptionKeyError):
        FernetSecretCipher(generate_key()).decrypt(token)
    with pytest.raises(EncryptionKeyError, match="not set"):
        FernetSecretCipher(None).encrypt("x")
    with pytest.raises(EncryptionKeyError, match="not valid"):
        FernetSecretCipher("short").encrypt("x")
