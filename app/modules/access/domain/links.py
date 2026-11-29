"""Temporary links: a code that opens one clip with its own ACL (decision 28, B-069)."""

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.modules.access.domain.rules import Action
from app.shared.domain.actor import Actor

CODE_BYTES = 16  # ~128 bits, 22 URL-safe characters (decision 28a)
PREFIX_LENGTH = 6  # what the lists show of a code, which is never stored in clear


class LinkAudience(StrEnum):
    ANYONE = "anyone"  # whoever has the code, with or without a session
    REGISTERED = "registered"  # whoever has the code and a session


class LinkStatus(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class InvalidLinkError(ValueError):
    """A link without «view»: under decision 27 no other action works without it."""


def new_code() -> str:
    return secrets.token_urlsafe(CODE_BYTES)


def hash_code(code: str) -> str:
    # A plain hash is enough: the code is 128 random bits, so there is nothing to guess from a leaked hash.
    return hashlib.sha256(code.encode()).hexdigest()


@dataclass(frozen=True)
class TemporaryLink:
    """A link to one clip. Only the hash of its code is kept (phase A answer)."""

    clip_id: UUID
    code_hash: str
    code_prefix: str
    audience: LinkAudience
    actions: frozenset[Action]
    expires_at: datetime
    created_by: UUID
    created_at: datetime
    id: UUID | None = None
    revoked_at: datetime | None = None
    uses: int = 0
    last_used_at: datetime | None = None
    # Only on the link just created: the code itself, shown once.
    code: str | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if Action.VIEW not in self.actions:
            raise InvalidLinkError("a link needs «view»")

    def status(self, now: datetime) -> LinkStatus:
        if self.revoked_at is not None:
            return LinkStatus.REVOKED
        if now >= self.expires_at:
            return LinkStatus.EXPIRED
        return LinkStatus.ACTIVE

    def admits(self, actor: Actor | None, action: Action, now: datetime) -> bool:
        """Whether this link lets ``actor`` do ``action`` on its clip now.

        «Interact» always needs a session, whatever the audience (phase A answer).
        """
        if self.status(now) != LinkStatus.ACTIVE or action not in self.actions:
            return False
        if actor is None:
            return self.audience == LinkAudience.ANYONE and action != Action.INTERACT
        return True
