"""Create, list and revoke temporary links (decision 28, B-069)."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from app.modules.access.application.rules import AccessError, AccessPermissionError
from app.modules.access.domain.links import (
    PREFIX_LENGTH,
    LinkAudience,
    TemporaryLink,
    hash_code,
    new_code,
)
from app.modules.access.domain.ports import TemporaryLinkRepository
from app.modules.access.domain.rules import Action, ClipFacts, Scope, can_manage
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class LinkNotFoundError(AccessError):
    pass


class LinkDurationError(AccessError):
    """The duration asked for is not between 1 hour and the maximum of «Configuración»."""

    def __init__(self, max_hours: int) -> None:
        super().__init__(f"expires_in_hours must be between 1 and {max_hours}")
        self.max_hours = max_hours


@dataclass(frozen=True)
class LinkLimits:
    """The durations of «Configuración» › Acceso, read on each use."""

    default_days: int
    max_days: int


@dataclass(frozen=True)
class NewLink:
    audience: LinkAudience
    actions: frozenset[Action]
    expires_in_hours: int | None = None  # None: the default of «Configuración»


def _describe(link: TemporaryLink) -> dict:
    return {
        "clip_id": str(link.clip_id),
        "audience": link.audience.value,
        "actions": sorted(action.value for action in link.actions),
        "expires_at": link.expires_at.isoformat(),
    }


class ManageLinks:
    """The owner of a clip and the admins create and revoke its links.

    Why it exists:
        A link opens its clip to people the clip's rules may keep out, so only
        whoever manages those rules (``can_manage``) handles its links. Like the
        rules, it is audited unless an owner acts on its own clip. The code is
        returned once, on the link just created; only its hash is stored.

    Raises:
        AccessPermissionError: the actor does not manage the rules of that clip.
        LinkDurationError: the duration is under 1 hour or over the maximum.
        LinkNotFoundError: no such link on that clip.
        InvalidLinkError: the actions do not include «view».
    """

    def __init__(
        self,
        links: TemporaryLinkRepository,
        unit_of_work: UnitOfWork,
        audit: AuditLog,
        now: Callable[[], datetime],
        limits: Callable[[], LinkLimits],
    ) -> None:
        self.links = links
        self.unit_of_work = unit_of_work
        self.audit = audit
        self.now = now
        self.limits = limits

    def create(self, actor: Actor, clip: ClipFacts, new: NewLink) -> TemporaryLink:
        self._require(actor, clip)
        limits = self.limits()
        max_hours = limits.max_days * 24
        hours = new.expires_in_hours if new.expires_in_hours is not None else min(limits.default_days, limits.max_days) * 24
        if not 1 <= hours <= max_hours:
            raise LinkDurationError(max_hours)
        code = new_code()
        now = self.now()
        link = self.links.add(
            TemporaryLink(
                clip_id=clip.id,
                code_hash=hash_code(code),
                code_prefix=code[:PREFIX_LENGTH],
                audience=new.audience,
                actions=new.actions,
                expires_at=now + timedelta(hours=hours),
                created_by=actor.id,
                created_at=now,
            )
        )
        self._audit(actor, "access.link.create", link, clip)
        self.unit_of_work.commit()
        logger.info("Temporary link created link_id=%s %s", link.id, " ".join(f"{k}={v}" for k, v in _describe(link).items()))
        return replace(link, code=code)

    def of_clip(self, actor: Actor, clip: ClipFacts) -> list[TemporaryLink]:
        self._require(actor, clip)
        return self.links.of_clip(clip.id)

    def mine(self, actor: Actor, limit: int, offset: int) -> tuple[list[TemporaryLink], int]:
        return self.links.of_creator(actor.id, limit, offset)

    def revoke(self, actor: Actor, clip: ClipFacts, link_id: UUID) -> None:
        """Revoke a link of ``clip``. Revoking it again keeps the first date."""
        self._require(actor, clip)
        link = self.links.get(link_id)
        if link is None or link.clip_id != clip.id:
            raise LinkNotFoundError  # also a link asked for through another clip
        if link.revoked_at is not None:
            return
        revoked = replace(link, revoked_at=self.now())
        self.links.save(revoked)
        self._audit(actor, "access.link.revoke", revoked, clip)
        self.unit_of_work.commit()
        logger.info("Temporary link revoked link_id=%s clip_id=%s", link_id, clip.id)

    def _require(self, actor: Actor, clip: ClipFacts) -> None:
        if not can_manage(actor, Scope.clip(clip.id), clip.owner_id):
            raise AccessPermissionError

    def _audit(self, actor: Actor, action: str, link: TemporaryLink, clip: ClipFacts) -> None:
        if clip.owner_id == actor.id:
            return  # an owner acting on its own clip, as with the rules
        self.audit.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action=action,
                entity_type="temporary_link",
                entity_id=str(link.id),
                metadata=_describe(link),
            )
        )
