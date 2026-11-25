from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.modules.settings.application.errors import ChangeNotFoundError, SectionValidationError
from app.modules.settings.application.registry import SectionRegistry
from app.modules.settings.application.store import SettingsStore
from app.modules.settings.domain.model import UNSET, ChangeAuthor, StoredValue
from app.modules.settings.domain.ports import SecretCipher, SettingsRepository
from app.modules.settings.domain.section import SettingsSection, is_secret_field, plain_value
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


def _validate(section: type[SettingsSection], data: dict[str, Any]) -> SettingsSection:
    try:
        return section.model_validate(data)
    except ValidationError as error:
        problems = []
        for problem in error.errors():
            key = str(problem["loc"][0]) if problem["loc"] else ""
            field = section.model_fields.get(key)
            label = (field.title if field and field.title else key) or section.section_title
            problems.append((label, problem["msg"]))
        raise SectionValidationError(problems) from error


def _json_values(section: type[SettingsSection], instance: SettingsSection) -> dict[str, Any]:
    dumped = instance.model_dump(mode="json")
    for key in section.model_fields:
        if is_secret_field(section, key):
            dumped[key] = plain_value(getattr(instance, key))
    return dumped


class _SettingsWriter:
    def __init__(
        self,
        registry: SectionRegistry,
        repository: SettingsRepository,
        cipher: SecretCipher,
        unit_of_work: UnitOfWork,
        store: SettingsStore,
    ) -> None:
        self.registry = registry
        self.repository = repository
        self.cipher = cipher
        self.unit_of_work = unit_of_work
        self.store = store

    def _stored(self, section_key: str) -> dict[str, StoredValue]:
        return {row.key: row for row in self.repository.list_values() if row.section == section_key}

    def _current_plain(self, section: type[SettingsSection], stored: dict[str, StoredValue]) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for key, row in stored.items():
            if key in section.model_fields:
                data[key] = self.cipher.decrypt(row.value) if row.encrypted else row.value
        return data

    def _finish(self) -> None:
        self.unit_of_work.commit()
        # This process sees the change at once; the others within REFRESH_SECONDS.
        self.store.invalidate()


class UpdateSettings(_SettingsWriter):
    """Save the fields an owner changed in one section, with their history.

    Why it exists:
        Decision 32a: only what differs from the code default is stored, and
        every change keeps the old and new value, who and when. Secrets
        (decision 32b) are encrypted before saving; an empty secret means "keep
        the current one", because the backoffice never shows it.

    Raises:
        UnknownSectionError: no section with that key.
        SectionValidationError: a value breaks the section's types or limits.
        EncryptionKeyError: a secret was given and ENCRYPTION_KEY is not usable.
    """

    def execute(self, section_key: str, changes: dict[str, Any], author: ChangeAuthor) -> list[str]:
        section = self.registry.get(section_key)
        stored = self._stored(section_key)
        current = self._current_plain(section, stored)

        changes = {
            key: value
            for key, value in changes.items()
            if key in section.model_fields and not (is_secret_field(section, key) and value in (None, ""))
        }
        validated = _validate(section, {**current, **changes})
        new_values = _json_values(section, validated)
        defaults = _json_values(section, section())
        before = _json_values(section, _validate(section, current))

        changed: list[str] = []
        for key in changes:
            if new_values[key] == before[key]:
                continue
            secret = is_secret_field(section, key)
            old_raw = stored[key].value if key in stored else UNSET
            if not secret and new_values[key] == defaults[key]:
                self.repository.delete_value(section_key, key)
                new_raw = UNSET
            else:
                new_raw = self.cipher.encrypt(new_values[key]) if secret else new_values[key]
                self.repository.save_value(section_key, key, new_raw, encrypted=secret, author=author)
            self.repository.add_change(section_key, key, old=old_raw, new=new_raw, encrypted=secret, author=author)
            changed.append(key)

        if changed:
            self._finish()
            logger.info(
                "Settings changed section=%s keys=%s by=%s",
                section_key,
                ",".join(changed),
                author.name,
            )
        return changed


class RestoreSetting(_SettingsWriter):
    """Put back the value a field had before a change of the history.

    Why it exists:
        Decision 32a asks to see previous values and go back. Restoring is a
        change too, so it is recorded (with ``restored_from``) and can itself be
        undone. The old value is checked against today's limits first.

    Raises:
        ChangeNotFoundError, UnknownSectionError, SectionValidationError, EncryptionKeyError.
    """

    def execute(self, change_id: UUID, author: ChangeAuthor) -> str:
        change = self.repository.get_change(change_id)
        if change is None:
            raise ChangeNotFoundError(str(change_id))

        section = self.registry.get(change.section)
        if change.key not in section.model_fields:
            raise ChangeNotFoundError(str(change_id))

        stored = self._stored(change.section)
        current = self._current_plain(section, stored)
        target_raw = change.old
        if target_raw is UNSET:
            current.pop(change.key, None)
        else:
            current[change.key] = self.cipher.decrypt(target_raw) if change.encrypted else target_raw
        _validate(section, current)

        old_raw = stored[change.key].value if change.key in stored else UNSET
        if target_raw is UNSET:
            self.repository.delete_value(change.section, change.key)
        else:
            self.repository.save_value(
                change.section, change.key, target_raw, encrypted=change.encrypted, author=author
            )
        self.repository.add_change(
            change.section,
            change.key,
            old=old_raw,
            new=target_raw,
            encrypted=change.encrypted,
            author=author,
            restored_from=change.id,
        )
        self._finish()
        logger.info(
            "Setting restored section=%s key=%s change_id=%s by=%s",
            change.section,
            change.key,
            change.id,
            author.name,
        )
        return change.key
