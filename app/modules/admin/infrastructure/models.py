# The admin tables moved out in step 1.3c: the audit log to shared (1.3c-1), the worker events to media (1.3c-3).
from app.shared.infrastructure.audit import AuditEntryModel as AdminAuditEntryModel  # noqa: F401
