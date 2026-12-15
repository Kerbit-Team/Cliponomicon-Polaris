from collections.abc import Callable, Iterator
from contextlib import contextmanager

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.shared.domain.actor import Actor, Role, has_role_at_least
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.domain.audit import AuditLog, AuditTrail
from app.shared.domain.locks import DistributedLock
from app.shared.domain.messaging import EventBus, Outbox
from app.shared.infrastructure.audit import SqlAlchemyAuditLog, SqlAlchemyAuditTrail
from app.shared.infrastructure.idempotency import IdempotencyRepository


def get_idempotency_repository() -> IdempotencyRepository:
    # Not the request session: the key is saved at once, and never together with what the use case has pending.
    return IdempotencyRepository(SessionLocal)


def get_audit_log(db: Session = Depends(get_db)) -> AuditLog:
    # Same request session as the unit of work: the entry is saved with the change it describes.
    return SqlAlchemyAuditLog(db)


def get_audit_trail(db: Session = Depends(get_db)) -> AuditTrail:
    return SqlAlchemyAuditTrail(db)


@contextmanager
def open_audit_trail(session_factory: Callable[[], Session] | None = None) -> Iterator[AuditTrail]:
    """The audit reader on a session of its own, for the backoffice (screens run outside ``Depends``)."""
    with (session_factory or SessionLocal)() as session:
        yield SqlAlchemyAuditTrail(session)


_event_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    """The process-wide bus (one NATS connection per process, opened on first use)."""
    global _event_bus
    if _event_bus is None:
        from app.shared.infrastructure.messaging.jetstream import JetStreamEventBus
        from config.settings import settings

        _event_bus = JetStreamEventBus(settings.nats_url)
    return _event_bus


_maintenance_watch = None


def get_maintenance_switch():
    """The maintenance mark in NATS (B-080): ``app maintenance`` and ``app restore`` turn it on and off."""
    from app.shared.infrastructure.maintenance import NatsMaintenanceSwitch

    return NatsMaintenanceSwitch(get_event_bus())


def maintenance_on() -> bool:
    """Whether maintenance is on, from the process-wide watch: never waits for NATS."""
    global _maintenance_watch
    if _maintenance_watch is None:
        from app.shared.infrastructure.maintenance import MaintenanceWatch

        _maintenance_watch = MaintenanceWatch(get_maintenance_switch())
    return _maintenance_watch.is_on()


class UnsupportedDatabaseError(RuntimeError):
    pass


def get_distributed_lock(database_url: str | None = None) -> DistributedLock:
    """The lock adapter for the database engine in ``DATABASE_URL``.

    Raises:
        UnsupportedDatabaseError: the engine has no lock (SQLite, only for tests): failing is better than running
            two active instances by mistake.
    """
    from sqlalchemy.engine import make_url

    from app.shared.infrastructure.locks.mysql import MySqlDistributedLock
    from app.shared.infrastructure.locks.postgres import PostgresDistributedLock
    from config.settings import settings

    url = database_url or settings.database_url
    backend = make_url(url).get_backend_name()
    if backend in ("mysql", "mariadb"):
        return MySqlDistributedLock(url)
    if backend == "postgresql":
        return PostgresDistributedLock(url)
    raise UnsupportedDatabaseError(f"No distributed lock for the '{backend}' database")


def get_outbox(db: Session = Depends(get_db)) -> Outbox:
    """For use cases that write an event without an entity: same request session as the unit of work."""
    from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox

    return SqlAlchemyOutbox(db)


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
