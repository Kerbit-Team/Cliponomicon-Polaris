from dataclasses import dataclass

from app.modules.accounts.application.superuser import has_superuser
from app.modules.accounts.domain.ports import UserRepository


@dataclass(frozen=True)
class AccountsOverview:
    has_super_admin: bool
    total_users: int
    active_users: int


def get_accounts_overview(user_repository: UserRepository) -> AccountsOverview:
    users = user_repository.list_users()
    return AccountsOverview(
        has_super_admin=has_superuser(user_repository),
        total_users=len(users),
        active_users=sum(1 for user in users if user.is_active),
    )
