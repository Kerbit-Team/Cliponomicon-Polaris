from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.shared.domain.actor import Actor, Role, has_role_at_least
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.db.session import get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.domain.audit import AuditLog
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.idempotency import IdempotencyRepository


def get_idempotency_repository(
    db: Session = Depends(get_db),
) -> IdempotencyRepository:
    return IdempotencyRepository(db)


def get_audit_log(db: Session = Depends(get_db)) -> AuditLog:
    # Same request session as the unit of work: the entry is saved with the change it describes.
    return SqlAlchemyAuditLog(db)


def get_unit_of_work(db: Session = Depends(get_db)) -> UnitOfWork:
    # FastAPI caches get_db per request, so repositories and this unit of work share one session.
    return SqlAlchemyUnitOfWork(db)


# Bearer token schemes shared by every route that needs an identity. They also
# describe the security of those routes in the OpenAPI document.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
optional_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def get_current_actor(token: str = Depends(oauth2_scheme)) -> Actor:
    """Return the authenticated actor or answer 401.

    Why it exists: this is the identity port that routes depend on. ``shared``
    only declares it; ``app.bootstrap`` binds the real implementation from
    ``accounts`` with ``app.dependency_overrides`` when the app is created.

    Raises:
        RuntimeError: if the app was created without binding an implementation.
    """
    raise RuntimeError("get_current_actor is not bound; create the app with app.bootstrap")


def get_optional_current_actor(
    token: str | None = Depends(optional_oauth2_scheme),
) -> Actor | None:
    """Return the authenticated actor, or None for anonymous requests.

    Why it exists: same port as ``get_current_actor`` for routes that also
    accept anonymous access. Bound by ``app.bootstrap``.

    Raises:
        RuntimeError: if the app was created without binding an implementation.
    """
    raise RuntimeError(
        "get_optional_current_actor is not bound; create the app with app.bootstrap"
    )


def require_actor_role(required_role: Role):
    def dependency(actor: Actor = Depends(get_current_actor)) -> Actor:
        if not has_role_at_least(actor.role, required_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions",
            )

        return actor

    return dependency


require_admin_actor = require_actor_role(Role.ADMIN)
require_super_admin_actor = require_actor_role(Role.SUPER_ADMIN)
