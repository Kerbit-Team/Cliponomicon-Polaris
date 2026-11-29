"""Create, list and revoke temporary links (decision 28, B-069)."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from app.modules.access.application.rules import AccessError, AccessPermissionError
from app.modules.access.domain.links import (
    PREFIX_LENGTH,
    LinkAudience,
    LinkStatus,
    TemporaryLink,
    hash_code,
    new_code,
)
from app.modules.access.domain.ports import TemporaryLinkRepository
from app.modules.access.domain.rules import Action, ClipFacts, Scope, can_manage, is_admin
from app.shared.domain.actor import Actor
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


class LinkNotFoundError(AccessError):
    pass


class LinkUnavailableError(AccessError):
    """The one answer for a link that does not work, whatever the reason (decision 28b).

    No such code, expired, revoked, a deleted clip, an audience or an action the
    link does not cover: the caller cannot tell which, nor whether the clip exists.
    """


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


MAX_CODE_LENGTH = 64  # a longer code is not one of ours; it is looked up as nothing, not refused differently


class LinkGrant:
    """Answers like ``CheckAccess``, but from one link: only its clip and only its actions.

    Why it exists:
        A link prevails over the clip's ACL (decision 28b), and the use cases
        that serve a clip (detail, files, reactions, favorites) already ask an
        object with ``can``. Given this one instead, they serve the clip through
        the link without knowing about links. Without a usable link it admits
        nothing, so every failure takes the same path.
    """

    def __init__(self, link: TemporaryLink | None, now: datetime) -> None:
        self.link = link
        self.now = now

    @property
    def clip_id(self) -> UUID | None:
        return self.link.clip_id if self.link is not None else None

    def can(self, actor: Actor | None, action: Action, clip: ClipFacts) -> bool:
        return self.link is not None and clip.id == self.link.clip_id and self.link.admits(actor, action, self.now)


class OpenLinks:
    """Find the link of a code and count its openings (decision 28b, B-069)."""

    def __init__(
        self, links: TemporaryLinkRepository, unit_of_work: UnitOfWork, now: Callable[[], datetime]
    ) -> None:
        self.links = links
        self.unit_of_work = unit_of_work
        self.now = now

    def grant(self, code: str) -> LinkGrant:
        now = self.now()
        link = self.links.by_code_hash(hash_code(code)) if len(code) <= MAX_CODE_LENGTH else None
        if link is not None and link.status(now) != LinkStatus.ACTIVE:
            link = None
        return LinkGrant(link, now)

    def record_use(self, grant: LinkGrant) -> None:
        """Count one opening of ``GET /links/{code}``; file requests do not count (phase A answer)."""
        if grant.link is None:
            return
        self.links.record_use(grant.link.id, self.now())
        self.unit_of_work.commit()


@dataclass(frozen=True)
class LinkView:
    """A link as the backoffice shows it: with the clip's title and the creator's name."""

    link: TemporaryLink
    status: LinkStatus
    clip_title: str | None  # None when the clip is gone (the deletion flow drops its links soon)
    creator_name: str | None


class LinksConsole:
    """Every temporary link, for admins; and revoking any of them (B-069).

    Why it exists:
        The API handles the links of one clip; the backoffice sees all of them
        (plan answer). Names come from ``RuleTargets``; permissions and audit
        stay in ``ManageLinks``.

    Raises:
        AccessPermissionError: the actor is not an admin.
        LinkNotFoundError: no such link.
    """

    def __init__(
        self, links: TemporaryLinkRepository, manage_links: ManageLinks, targets, now: Callable[[], datetime]
    ) -> None:
        self.links = links
        self.manage_links = manage_links
        self.targets = targets
        self.now = now

    def list(self, actor: Actor) -> list[LinkView]:
        self._require_admin(actor)
        now = self.now()
        return [
            LinkView(
                link,
                link.status(now),
                self.targets.scope_name(Scope.clip(link.clip_id)),
                self.targets.username(link.created_by),
            )
            for link in self.links.all()
        ]

    def revoke(self, actor: Actor, link_id: UUID) -> None:
        self._require_admin(actor)
        link = self.links.get(link_id)
        if link is None:
            raise LinkNotFoundError
        # A clip that is gone has no owner any more: the revocation is audited.
        clip = self.targets.clip(link.clip_id) or ClipFacts(id=link.clip_id, owner_id=None)  # type: ignore[arg-type]
        self.manage_links.revoke(actor, clip, link_id)

    def _require_admin(self, actor: Actor) -> None:
        if not is_admin(actor):
            raise AccessPermissionError


class PurgeOldLinks:
    """Runs ``access.links.purge``: forget links revoked or expired more than ``retention_days`` ago."""

    def __init__(
        self, links: TemporaryLinkRepository, unit_of_work: UnitOfWork, now: Callable[[], datetime], retention_days: int
    ) -> None:
        self.links = links
        self.unit_of_work = unit_of_work
        self.now = now
        self.retention_days = retention_days

    def execute(self) -> int:
        purged = self.links.purge(self.now() - timedelta(days=self.retention_days))
        self.unit_of_work.commit()
        logger.info("Purged old temporary links count=%s", purged)
        return purged
