"""The rules for merging a local account into an SSO one, or the other way round (B-082, decision 40)."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import UUID

from app.modules.accounts.domain.user import AuthProvider, User, UserRole

# The fields whose final value is chosen in the comparator, each from one of the two accounts.
MERGE_FIELDS = ("username", "display_name", "bio", "avatar_image", "role")


class MergeSide(StrEnum):
    """Which account a field's final value comes from."""

    SURVIVOR = "survivor"
    REMOVED = "removed"


class MergeRefusal(StrEnum):
    """Why a merge is refused; the backoffice turns each one into a message."""

    NOT_SUPER_ADMIN = "not_super_admin"
    NOT_FOUND = "not_found"
    SAME_ACCOUNT = "same_account"
    NOT_LOCAL_AND_SSO = "not_local_and_sso"
    INACTIVE = "inactive"
    UNKNOWN_FIELD = "unknown_field"
    NO_SUPER_ADMIN_LEFT = "no_super_admin_left"


class MergeNotAllowedError(Exception):
    def __init__(self, refusal: MergeRefusal) -> None:
        super().__init__(refusal.value)
        self.refusal = refusal


def merged_username(user_id: UUID) -> str:
    """The name the removed account takes while the flow runs: it frees its own and marks it as merged."""
    return f"merged-{user_id.hex}"


def is_sso(user: User) -> bool:
    return user.auth_provider == AuthProvider.OIDC and bool(user.oidc_subject)


def is_local(user: User) -> bool:
    return user.auth_provider == AuthProvider.LOCAL


@dataclass(frozen=True)
class MergePlan:
    """What the merge leaves: the survivor's final values and whether it takes the SSO identity."""

    survivor: User
    removed: User
    values: dict[str, Any]
    survivor_takes_sso: bool


def plan_merge(
    survivor: User, removed: User, choices: Mapping[str, MergeSide], super_admins: int
) -> MergePlan:
    """Check a merge and work out the survivor's final values.

    Why it exists:
        Only a local account and an SSO one merge, both active, and the result
        only signs in through SSO (B-082). Each field of ``MERGE_FIELDS`` takes
        the value of the account chosen for it, the survivor's when not chosen.
        The role is chosen like any field, but the instance must keep at least
        one super admin (answer of 2026-11-30). ``super_admins`` is how many
        there are now, these two included.

    Raises:
        MergeNotAllowedError: with the refusal.
    """
    if survivor.id == removed.id:
        raise MergeNotAllowedError(MergeRefusal.SAME_ACCOUNT)
    # Before the pair check: an account already merged is blocked, and that is the reason to give.
    if not (survivor.is_active and removed.is_active):
        raise MergeNotAllowedError(MergeRefusal.INACTIVE)
    if not ((is_local(survivor) and is_sso(removed)) or (is_sso(survivor) and is_local(removed))):
        raise MergeNotAllowedError(MergeRefusal.NOT_LOCAL_AND_SSO)
    if set(choices) - set(MERGE_FIELDS):
        raise MergeNotAllowedError(MergeRefusal.UNKNOWN_FIELD)

    values = {
        field: getattr(removed if choices.get(field) == MergeSide.REMOVED else survivor, field)
        for field in MERGE_FIELDS
    }
    lost = sum(user.role == UserRole.SUPER_ADMIN for user in (survivor, removed))
    if super_admins - lost + (values["role"] == UserRole.SUPER_ADMIN) < 1:
        raise MergeNotAllowedError(MergeRefusal.NO_SUPER_ADMIN_LEFT)
    return MergePlan(survivor, removed, values, survivor_takes_sso=is_local(survivor))
