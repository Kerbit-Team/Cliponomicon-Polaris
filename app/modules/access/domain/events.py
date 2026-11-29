"""Events access emits (catalogue in `docs/notes/events.md`)."""

from uuid import UUID

from app.shared.domain.events import DomainEvent


class RulesChanged(DomainEvent):
    """An ACL rule was added or removed (B-073): whoever counts what anonymous visitors see may recount.

    ``scope_id`` is the clip, category or tag of the rule (None for the instance). ``clip_owner_id`` is
    the owner of the clip, for a clip rule only: then only that owner's counts can change.
    """

    event_type = "access.rules.changed"
    module = "access"

    scope_type: str
    scope_id: UUID | None = None
    clip_owner_id: UUID | None = None
