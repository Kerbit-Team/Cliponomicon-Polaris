from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.settings.domain.model import UNSET, ChangeAuthor, SettingChange, StoredValue
from app.modules.settings.domain.ports import SettingsRepository
from app.modules.settings.infrastructure.models import SettingChangeModel, SettingValueModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


def _wrap(value: Any) -> dict | None:
    return None if value is UNSET else {"v": value}


def _unwrap(value: dict | None) -> Any:
    return UNSET if value is None else value.get("v")


def _change_to_domain(model: SettingChangeModel) -> SettingChange:
    return SettingChange(
        id=UUID(model.id),
        section=model.section,
        key=model.key,
        old=_unwrap(model.old_value),
        new=_unwrap(model.new_value),
        encrypted=model.encrypted,
        changed_by_id=UUID(model.changed_by_id) if model.changed_by_id else None,
        changed_by_name=model.changed_by_name,
        changed_at=model.changed_at,
        restored_from=UUID(model.restored_from_id) if model.restored_from_id else None,
    )


class SqlAlchemySettingsRepository(SettingsRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_values(self) -> list[StoredValue]:
        models = self.session.scalars(select(SettingValueModel)).all()
        return [
            StoredValue(section=m.section, key=m.key, value=_unwrap(m.value), encrypted=m.encrypted)
            for m in models
        ]

    def save_value(self, section: str, key: str, value: Any, *, encrypted: bool, author: ChangeAuthor) -> None:
        model = self.session.get(SettingValueModel, (section, key))
        if model is None:
            model = SettingValueModel(section=section, key=key)
            self.session.add(model)
        model.value = _wrap(value)
        model.encrypted = encrypted
        model.updated_by_id = str(author.id) if author.id else None
        flush_changes(self.session)

    def delete_value(self, section: str, key: str) -> None:
        model = self.session.get(SettingValueModel, (section, key))
        if model is not None:
            self.session.delete(model)
            flush_changes(self.session)

    def add_change(
        self,
        section: str,
        key: str,
        *,
        old: Any,
        new: Any,
        encrypted: bool,
        author: ChangeAuthor,
        restored_from: UUID | None = None,
    ) -> SettingChange:
        model = SettingChangeModel(
            section=section,
            key=key,
            old_value=_wrap(old),
            new_value=_wrap(new),
            encrypted=encrypted,
            changed_by_id=str(author.id) if author.id else None,
            changed_by_name=author.name,
            restored_from_id=str(restored_from) if restored_from else None,
        )
        self.session.add(model)
        flush_changes(self.session)
        self.session.refresh(model)
        return _change_to_domain(model)

    def list_changes(self, section: str, *, limit: int = 50) -> list[SettingChange]:
        models = self.session.scalars(
            select(SettingChangeModel)
            .where(SettingChangeModel.section == section)
            .order_by(SettingChangeModel.changed_at.desc(), SettingChangeModel.id.desc())
            .limit(limit)
        ).all()
        return [_change_to_domain(m) for m in models]

    def get_change(self, change_id: UUID) -> SettingChange | None:
        model = self.session.get(SettingChangeModel, str(change_id))
        return _change_to_domain(model) if model is not None else None
