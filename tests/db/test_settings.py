from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.bootstrap.cli import generate_key
from app.modules.settings.application.change_settings import RestoreSetting, UpdateSettings
from app.modules.settings.application.errors import EncryptionKeyError, SectionValidationError
from app.modules.settings.application.registry import SectionRegistry
from app.modules.settings.application.store import SettingsStore
from app.modules.settings.domain.model import UNSET, ChangeAuthor
from app.modules.settings.infrastructure.cipher import FernetSecretCipher
from app.modules.settings.infrastructure.models import SettingChangeModel, SettingValueModel
from app.modules.settings.infrastructure.repository import SqlAlchemySettingsRepository
from app.modules.settings.public import Field, SettingsSection
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork

AUTHOR = ChangeAuthor(id=uuid4(), name="root")


class DemoSettings(SettingsSection):
    section_key = "demo"
    section_title = "Demo"

    limit: int = Field(2, ge=1, le=10, title="Límite")
    token: SecretStr | None = Field(None, title="Token")


@pytest.fixture
def services(session_factory):
    key = generate_key()

    def build(cipher_key=key):
        session = session_factory()
        registry = SectionRegistry()
        registry.register(DemoSettings)
        repository = SqlAlchemySettingsRepository(session)
        cipher = FernetSecretCipher(cipher_key)

        def loader():
            with session_factory() as other:
                return SqlAlchemySettingsRepository(other).list_values()

        store = SettingsStore(loader, lambda: cipher)
        args = (registry, repository, cipher, SqlAlchemyUnitOfWork(session), store)
        return UpdateSettings(*args), RestoreSetting(*args), repository, store

    return build


@pytest.mark.db
def test_only_changed_values_are_stored_with_history(services, read) -> None:
    update, _, repository, store = services()

    assert update.execute("demo", {"limit": 5}, AUTHOR) == ["limit"]

    [row] = read(select(SettingValueModel))
    assert (row.section, row.key, row.value, row.encrypted) == ("demo", "limit", {"v": 5}, False)
    [change] = read(select(SettingChangeModel))
    assert (change.old_value, change.new_value, change.changed_by_name) == (None, {"v": 5}, "root")
    assert store.get(DemoSettings).limit == 5


@pytest.mark.db
def test_same_value_is_not_a_change(services, read) -> None:
    update, *_ = services()

    assert update.execute("demo", {"limit": 2}, AUTHOR) == []
    assert read(select(SettingChangeModel)) == []


@pytest.mark.db
def test_back_to_default_deletes_the_stored_value(services, read) -> None:
    update, _, repository, _ = services()
    update.execute("demo", {"limit": 5}, AUTHOR)

    update.execute("demo", {"limit": 2}, AUTHOR)

    assert read(select(SettingValueModel)) == []
    latest = repository.list_changes("demo")[0]
    assert (latest.old, latest.new) == (5, UNSET)


@pytest.mark.db
def test_invalid_value_is_rejected_and_nothing_is_saved(services, read) -> None:
    update, *_ = services()

    with pytest.raises(SectionValidationError) as error:
        update.execute("demo", {"limit": 50}, AUTHOR)

    assert error.value.errors[0][0] == "Límite"
    assert read(select(SettingValueModel)) == []
    assert read(select(SettingChangeModel)) == []


@pytest.mark.db
def test_secrets_are_stored_encrypted_and_empty_means_unchanged(services, read) -> None:
    update, _, repository, store = services()

    update.execute("demo", {"token": "s3cr3t"}, AUTHOR)
    assert update.execute("demo", {"token": "", "limit": 3}, AUTHOR) == ["limit"]

    stored = {row.key: row for row in read(select(SettingValueModel))}
    assert stored["token"].encrypted is True
    assert "s3cr3t" not in str(stored["token"].value)
    history = read(select(SettingChangeModel))
    assert all("s3cr3t" not in str(change.new_value) for change in history)
    assert store.get(DemoSettings).token.get_secret_value() == "s3cr3t"


@pytest.mark.db
def test_secret_without_encryption_key_is_refused(services, read) -> None:
    update, *_ = services(cipher_key=None)

    with pytest.raises(EncryptionKeyError):
        update.execute("demo", {"token": "s3cr3t"}, AUTHOR)
    assert read(select(SettingValueModel)) == []


@pytest.mark.db
def test_restore_puts_back_the_previous_value_and_is_recorded(services, read) -> None:
    update, restore, repository, store = services()
    update.execute("demo", {"limit": 5}, AUTHOR)
    update.execute("demo", {"limit": 8}, AUTHOR)
    change_to_8 = repository.list_changes("demo")[0]

    restore.execute(change_to_8.id, AUTHOR)

    assert store.get(DemoSettings).limit == 5
    latest = repository.list_changes("demo")[0]
    assert (latest.old, latest.new, latest.restored_from) == (8, 5, change_to_8.id)


@pytest.mark.db
def test_restore_of_first_change_goes_back_to_default(services, read) -> None:
    update, restore, repository, store = services()
    update.execute("demo", {"limit": 5}, AUTHOR)

    restore.execute(repository.list_changes("demo")[0].id, AUTHOR)

    assert read(select(SettingValueModel)) == []
    assert store.get(DemoSettings).limit == 2
