from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

MASK = "••••••"


@dataclass(frozen=True)
class StoredValue:
    """A value the owner changed. ``value`` is the plain value, or the ciphertext when encrypted."""

    section: str
    key: str
    value: Any
    encrypted: bool


@dataclass(frozen=True)
class ChangeAuthor:
    id: UUID | None
    name: str


@dataclass(frozen=True)
class Unset:
    """Marks "no stored value" (the code default applies) in a change."""


UNSET = Unset()


@dataclass(frozen=True)
class SettingChange:
    """One entry of the history. ``old``/``new`` are ``UNSET`` when it was the default."""

    id: UUID
    section: str
    key: str
    old: Any
    new: Any
    encrypted: bool
    changed_by_id: UUID | None
    changed_by_name: str | None
    changed_at: datetime
    restored_from: UUID | None = None
