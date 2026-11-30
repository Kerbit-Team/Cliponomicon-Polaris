"""Events accounts emits (catalogue in `docs/notes/events.md`)."""

from uuid import UUID

from app.shared.domain.events import DomainEvent


class UsersMerged(DomainEvent):
    """Two accounts were merged (B-082): each module moves what ``removed_id`` had to ``survivor_id``.

    The removed account is blocked and still exists; the last step of the merge flow deletes it.
    """

    event_type = "accounts.users.merged"
    module = "accounts"

    survivor_id: UUID
    removed_id: UUID
