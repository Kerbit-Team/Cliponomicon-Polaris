from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

from app.modules.settings.domain.model import ChangeAuthor, SettingChange, StoredValue


class SettingsRepository(ABC):
    @abstractmethod
    def list_values(self) -> list[StoredValue]:
        pass

    @abstractmethod
    def save_value(self, section: str, key: str, value: Any, *, encrypted: bool, author: ChangeAuthor) -> None:
        pass

    @abstractmethod
    def delete_value(self, section: str, key: str) -> None:
        pass

    @abstractmethod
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
        pass

    @abstractmethod
    def list_changes(self, section: str, *, limit: int = 50) -> list[SettingChange]:
        pass

    @abstractmethod
    def get_change(self, change_id: UUID) -> SettingChange | None:
        pass


class SecretCipher(ABC):
    @abstractmethod
    def encrypt(self, plain: str) -> str:
        pass

    @abstractmethod
    def decrypt(self, token: str) -> str:
        pass
