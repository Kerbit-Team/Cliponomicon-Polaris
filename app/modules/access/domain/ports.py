from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from app.modules.access.domain.links import TemporaryLink
from app.modules.access.domain.rules import AccessRule, Action, ClipFacts, Scope, ScopeType, Subject, ViewFilter


class AccessRuleRepository(ABC):
    @abstractmethod
    def add(self, rule: AccessRule) -> AccessRule:
        """Store a new rule; the rule comes with its id and creation time."""

    @abstractmethod
    def find(self, subject: Subject, action: Action, scope: Scope) -> AccessRule | None:
        """The rule with that subject, action and scope, if any (there is at most one)."""

    @abstractmethod
    def get(self, rule_id: UUID) -> AccessRule | None:
        pass

    @abstractmethod
    def remove(self, rule_id: UUID) -> None:
        pass

    @abstractmethod
    def of_subject(self, subject: Subject) -> list[AccessRule]:
        """The rules of one subject (a user's, for an account merge)."""

    @abstractmethod
    def of_scope(self, scope: Scope) -> list[AccessRule]:
        pass

    @abstractmethod
    def all(self) -> list[AccessRule]:
        """Every rule, oldest first (the backoffice «Reglas de acceso»)."""

    @abstractmethod
    def touching(self, clip: ClipFacts, subjects: frozenset[Subject]) -> list[AccessRule]:
        """The rules of ``subjects`` on the clip, its categories, its tags or the instance."""

    @abstractmethod
    def for_listing(self, subjects: frozenset[Subject]) -> list[AccessRule]:
        """Every «view» rule of ``subjects``, whatever its scope."""

    @abstractmethod
    def remove_of_clip(self, clip_id: UUID) -> int:
        """Delete the rules of a clip; returns how many."""


class UserDirectory(ABC):
    """Whether a user exists; ``accounts`` answers it (B-068, phase C)."""

    @abstractmethod
    def exists(self, user_id: UUID) -> bool:
        pass


class RuleTargets(ABC):
    """Names and ids of what a rule points at, for the backoffice (B-068, phase C).

    ``access`` does not know users, categories, tags or clips; ``accounts``,
    ``catalog`` and ``videos`` answer through this port.
    """

    @abstractmethod
    def user_id(self, username: str) -> UUID | None:
        pass

    @abstractmethod
    def username(self, user_id: UUID) -> str | None:
        pass

    @abstractmethod
    def scope_id(self, scope_type: ScopeType, name: str) -> UUID | None:
        """A category or tag by its exact name, ignoring case."""

    @abstractmethod
    def scope_name(self, scope: Scope) -> str | None:
        """The name of a category or tag, or the title of a clip; ``None`` if it no longer exists."""

    @abstractmethod
    def clip(self, clip_id: UUID) -> ClipFacts | None:
        pass


class DecisionCacheUnavailable(Exception):
    """The cache could not answer; whoever asked decides from the database (decision 26)."""


class AccessDecisionCache(ABC):
    """Answers of the ACL kept for a while (decision 27c, phase D).

    Each answer expires after 5 minutes, and ``forget_all`` drops every one of
    them when a rule changes, by starting a new generation. The caller reads the
    generation before reading the rules and stores its answer under it, so an
    answer computed while a rule changed is never read again. Every method may
    raise ``DecisionCacheUnavailable``.
    """

    @abstractmethod
    def generation(self) -> str:
        pass

    @abstractmethod
    def view_filter(self, generation: str, actor_key: str) -> ViewFilter | None:
        pass

    @abstractmethod
    def store_view_filter(self, generation: str, actor_key: str, access: ViewFilter) -> None:
        pass

    @abstractmethod
    def decision(self, generation: str, key: str) -> bool | None:
        pass

    @abstractmethod
    def store_decision(self, generation: str, key: str, allowed: bool) -> None:
        pass

    @abstractmethod
    def forget_all(self) -> None:
        pass


class TemporaryLinkRepository(ABC):
    """The temporary links (decision 28, B-069). Like every repository, it never commits."""

    @abstractmethod
    def add(self, link: TemporaryLink) -> TemporaryLink:
        """Store a new link; it comes back with its id."""

    @abstractmethod
    def get(self, link_id: UUID) -> TemporaryLink | None:
        pass

    @abstractmethod
    def save(self, link: TemporaryLink) -> None:
        """Write back a link already stored (its revocation, its uses)."""

    @abstractmethod
    def of_clip(self, clip_id: UUID) -> list[TemporaryLink]:
        """The links of a clip, newest first."""

    @abstractmethod
    def of_creator(self, user_id: UUID, limit: int, offset: int) -> tuple[list[TemporaryLink], int]:
        """A page of the links ``user_id`` created, newest first, and how many there are."""

    @abstractmethod
    def remove_of_clip(self, clip_id: UUID) -> int:
        """Delete the links of a clip; returns how many."""

    @abstractmethod
    def reassign_creator(self, from_user_id: UUID, to_user_id: UUID) -> int:
        """Give the links one user created to another (account merge, B-082); returns how many."""

    @abstractmethod
    def all(self) -> list[TemporaryLink]:
        """Every link, newest first (the backoffice «Enlaces temporales»)."""

    @abstractmethod
    def purge(self, before: datetime) -> int:
        """Delete the links revoked or expired before ``before``; returns how many."""

    @abstractmethod
    def by_code_hash(self, code_hash: str) -> TemporaryLink | None:
        pass

    @abstractmethod
    def record_use(self, link_id: UUID, at: datetime) -> None:
        """Add one use and set the last one, in a single update (two openings at once both count)."""
