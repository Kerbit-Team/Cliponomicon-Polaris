from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.settings.application.change_settings import RestoreSetting, UpdateSettings
from app.modules.settings.application.registry import SectionRegistry
from app.modules.settings.application.store import SettingsStore
from app.modules.settings.domain.model import StoredValue
from app.modules.settings.domain.ports import SecretCipher, SettingsRepository
from app.modules.settings.infrastructure.cipher import FernetSecretCipher
from app.modules.settings.infrastructure.repository import SqlAlchemySettingsRepository
from app.shared.infrastructure.db.session import SessionLocal
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from config.settings import settings

# One registry and one in-memory store per process (decision 32d).
section_registry = SectionRegistry()


def get_secret_cipher() -> SecretCipher:
    return FernetSecretCipher(settings.encryption_key)


def _load_stored_values() -> list[StoredValue]:
    with SessionLocal() as session:
        return SqlAlchemySettingsRepository(session).list_values()


settings_store = SettingsStore(_load_stored_values, get_secret_cipher)


@dataclass(frozen=True)
class SettingsServices:
    repository: SettingsRepository
    update_settings: UpdateSettings
    restore_setting: RestoreSetting


@contextmanager
def open_settings_services(
    session_factory: Callable[[], Session] | None = None,
) -> Iterator[SettingsServices]:
    """Build the settings use cases on a session of their own (the backoffice has no ``Depends``)."""
    factory = session_factory or SessionLocal
    with factory() as session:
        repository = SqlAlchemySettingsRepository(session)
        unit_of_work = SqlAlchemyUnitOfWork(session)
        args = (section_registry, repository, get_secret_cipher(), unit_of_work, settings_store)
        yield SettingsServices(
            repository=repository,
            update_settings=UpdateSettings(*args),
            restore_setting=RestoreSetting(*args),
        )
