"""Audit log port: who did what to which entity (shared by every module)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class AuditEntry:
    actor_id: UUID
    actor_name: str
    action: str
    entity_type: str
    entity_id: str
    metadata: dict[str, Any] = field(default_factory=dict)
    result: str = "success"


class AuditLog(ABC):
    """Records sensitive actions done by admins (backoffice and API).

    Why it exists:
        Before step 1.3c only the ``admin`` router audited its actions. Use cases
        of any module record through this port, in the same transaction as the
        change they describe, so an entry exists only if the change was saved.
        Never put secrets (passwords, tokens) in ``metadata``.
    """

    @abstractmethod
    def record(self, entry: AuditEntry) -> None:
        pass


class NullAuditLog(AuditLog):
    """Records nothing: for callers that audit by other means (the ``admin`` router, until step 1.10)."""

    def record(self, entry: AuditEntry) -> None:
        return None


@dataclass(frozen=True)
class AuditRecord:
    """A saved entry, as the backoffice and ``/admin/audit`` read it."""

    id: str
    actor_id: str
    actor_name: str
    action: str
    entity_type: str
    entity_id: str
    result: str
    metadata: dict[str, Any] | None
    created_at: datetime


@dataclass(frozen=True)
class AuditFilters:
    search: str | None = None  # in the actor name or the entity id
    action: str | None = None
    entity_type: str | None = None
    result: str | None = None


@dataclass(frozen=True)
class AuditPage:
    items: list[AuditRecord]
    total: int


class AuditTrail(ABC):
    """Reads the audit log (step 1.3c-4); writing stays in ``AuditLog``."""

    @abstractmethod
    def list(self, filters: AuditFilters, *, limit: int, offset: int) -> AuditPage:
        """Newest first."""

    @abstractmethod
    def get(self, entry_id: str) -> AuditRecord | None: ...
