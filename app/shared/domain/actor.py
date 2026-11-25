from dataclasses import dataclass
from enum import Enum
from uuid import UUID


class Role(str, Enum):
    USER = "user"
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"


ROLE_RANKS: dict[Role, int] = {
    Role.USER: 1,
    Role.ADMIN: 2,
    Role.SUPER_ADMIN: 3,
}


def has_role_at_least(actual_role: Role, required_role: Role) -> bool:
    return ROLE_RANKS[actual_role] >= ROLE_RANKS[required_role]


@dataclass(frozen=True)
class Actor:
    """Identity of whoever makes the current request.

    Why it exists: modules need to know who is calling (id and role) without
    depending on ``accounts`` or on how the identity was obtained. Today
    ``accounts`` builds it from the local JWT; a future gateway can provide it
    instead without touching the routes.
    """

    id: UUID
    role: Role
    # Shown in the audit log; optional so an actor can still be built from id and role alone.
    name: str | None = None

    @property
    def display_name(self) -> str:
        return self.name or str(self.id)
