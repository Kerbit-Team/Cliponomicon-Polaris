"""Merging a local account and an SSO one (B-082, decision 40).

``MergeUsers`` does what belongs to accounts at once and announces the merge;
the ``accounts.users.merge`` flow then has each module move what it keeps
about the removed account, and ``DeleteRemovedAccount`` deletes it last.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.modules.accounts.domain.events import UsersMerged
from app.modules.accounts.domain.merge import (
    MergeNotAllowedError,
    MergeRefusal,
    MergeSide,
    merged_username,
    plan_merge,
)
from app.modules.accounts.domain.ports import UserRepository
from app.modules.accounts.domain.sessions import RevokeReason, SessionRepository
from app.modules.accounts.domain.user import User, UserRole
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.messaging import Outbox
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class MergeUsersCommand:
    survivor_id: UUID
    removed_id: UUID
    # Field of MERGE_FIELDS -> which account its final value comes from; the survivor's when missing.
    choices: Mapping[str, MergeSide] = field(default_factory=dict)


@dataclass(frozen=True)
class MergeResult:
    survivor: User
    # The actor was one of the two accounts: its own session is closed too.
    closed_own_session: bool


class MergeUsers:
    def __init__(
        self,
        user_repository: UserRepository,
        sessions: SessionRepository,
        unit_of_work: UnitOfWork,
        audit_log: AuditLog,
        outbox: Outbox,
        now: Callable[[], datetime],
    ) -> None:
        self.user_repository = user_repository
        self.sessions = sessions
        self.unit_of_work = unit_of_work
        self.audit_log = audit_log
        self.outbox = outbox
        self.now = now

    def execute(self, actor: User, command: MergeUsersCommand) -> MergeResult:
        """Merge ``removed_id`` into ``survivor_id``, in one transaction.

        Why it exists:
            Only a super admin merges (answer of 2026-11-30). The removed
            account is blocked and renamed (``merged_username``), which frees
            its username for the survivor and marks it for the last step of
            the flow. The survivor keeps its UUID, takes the SSO identity if it
            was the local one, and gets the chosen values. Both accounts lose
            their sessions. Both rows are read locked, so two merges of the same
            pair cannot both pass the checks. ``UsersMerged`` goes to the outbox in the same
            transaction, so the flow starts only if all this was saved.

        Raises:
            MergeNotAllowedError: with the refusal (see ``plan_merge``).
        """
        if actor.role != UserRole.SUPER_ADMIN:
            raise MergeNotAllowedError(MergeRefusal.NOT_SUPER_ADMIN)
        # Locked: a second merge of the same pair (a double click) waits, then finds the removed one blocked.
        survivor = self.user_repository.get_by_id(command.survivor_id, lock=True)
        removed = self.user_repository.get_by_id(command.removed_id, lock=True)
        if survivor is None or removed is None:
            raise MergeNotAllowedError(MergeRefusal.NOT_FOUND)
        plan = plan_merge(
            survivor, removed, command.choices, self.user_repository.count_with_role(UserRole.SUPER_ADMIN)
        )
        before = {"survivor": survivor.username, "removed": removed.username}

        # The removed account goes first: it frees its username and its SSO identity.
        self.user_repository.update(removed.id, username=merged_username(removed.id), is_active=False)
        if plan.survivor_takes_sso:
            self.user_repository.move_oidc_identity(removed.id, survivor.id)
        values = plan.values
        merged = self.user_repository.update(
            survivor.id,
            username=values["username"],
            display_name=values["display_name"],
            bio=values["bio"],
            avatar_image=values["avatar_image"],
            role=values["role"].value,
            clear_display_name=values["display_name"] is None,
            clear_bio=values["bio"] is None,
            clear_avatar_image=values["avatar_image"] is None,
        )
        now = self.now()
        for user_id in (survivor.id, removed.id):
            self.sessions.revoke_all(user_id, RevokeReason.MERGED, now)
        self.audit_log.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.username,
                action="user.merge",
                entity_type="user",
                entity_id=str(survivor.id),
                metadata={
                    "removed_id": str(removed.id),
                    "usernames": before,
                    "choices": {name: str(side) for name, side in command.choices.items()},
                    "username": values["username"],
                    "role": values["role"].value,
                    "took_sso": plan.survivor_takes_sso,
                },
            )
        )
        self.outbox.add(UsersMerged(survivor_id=survivor.id, removed_id=removed.id))
        self.unit_of_work.commit()
        logger.info("users_merged survivor_id=%s removed_id=%s", survivor.id, removed.id)
        return MergeResult(survivor=merged, closed_own_session=actor.id in (survivor.id, removed.id))


class DeleteRemovedAccount:
    """Runs ``accounts.user.delete_merged``: the last step of the merge flow."""

    def __init__(self, user_repository: UserRepository, unit_of_work: UnitOfWork) -> None:
        self.user_repository = user_repository
        self.unit_of_work = unit_of_work

    def execute(self, removed_id: UUID) -> bool:
        """Delete the removed account of a merge; returns whether it deleted it.

        Why it exists:
            By now each module moved what the account had, so the cascade only
            takes what is left (its closed sessions, the clipper profile).
            It only deletes an account still blocked under ``merged_username``:
            if someone renamed or reactivated it, it is left alone and logged.
            Running it again after the deletion does nothing.
        """
        removed = self.user_repository.get_by_id(removed_id, lock=True)
        if removed is None:
            return False
        if removed.is_active or removed.username != merged_username(removed.id):
            logger.warning("merged_user_kept removed_id=%s reason=changed_after_merge", removed_id)
            return False
        self.user_repository.delete(removed.id)
        self.unit_of_work.commit()
        logger.info("merged_user_deleted removed_id=%s", removed_id)
        return True
