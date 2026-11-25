"""Audit log port: who did what to which entity (shared by every module)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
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
