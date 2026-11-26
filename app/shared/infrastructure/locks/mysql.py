import hashlib

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import NullPool

from app.shared.domain.locks import DistributedLock, LockHandle
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

LOCK_PREFIX = "cliponomicon:"
MAX_LOCK_NAME = 64  # MySQL and MariaDB refuse longer lock names


def mysql_lock_name(name: str) -> str:
    """The name given to MySQL: prefixed, and shortened with a hash if it would not fit.

    Why it exists:
        Lock names are server-wide, so the prefix keeps ours apart from other
        apps on the same server; MySQL refuses names over 64 characters.
    """
    full = f"{LOCK_PREFIX}{name}"
    if len(full) <= MAX_LOCK_NAME:
        return full
    digest = hashlib.sha256(name.encode()).hexdigest()[:16]
    return f"{full[: MAX_LOCK_NAME - len(digest) - 1]}~{digest}"


class MySqlLockHandle(LockHandle):
    def __init__(self, name: str, connection: Connection) -> None:
        self.name = name
        self._connection: Connection | None = connection

    def is_held(self) -> bool:
        if self._connection is None:
            return False
        try:
            owner = self._connection.execute(
                text("SELECT IS_USED_LOCK(:name) = CONNECTION_ID()"), {"name": mysql_lock_name(self.name)}
            ).scalar()
        except Exception:
            logger.warning("Lost the connection of a held lock lock=%s", self.name)
            return False
        return bool(owner)

    def release(self) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            return
        try:
            connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": mysql_lock_name(self.name)})
        except Exception:
            # The connection is gone, and with it the lock.
            logger.warning("Could not release a lock; its connection is closed anyway lock=%s", self.name)
        finally:
            connection.close()


class MySqlDistributedLock(DistributedLock):
    """``GET_LOCK`` on a connection of its own (also valid for MariaDB).

    The lock belongs to that connection: closing it, or the process dying,
    frees the lock. ``NullPool`` makes sure a released connection is really
    closed instead of going back to a pool.
    """

    def __init__(self, database_url: str | None = None, *, engine: Engine | None = None) -> None:
        if engine is None:
            if database_url is None:
                raise ValueError("database_url or engine is required")
            engine = create_engine(database_url, poolclass=NullPool)
        self.engine = engine

    def acquire(self, name: str, *, wait_seconds: float = 0) -> LockHandle | None:
        connection = self.engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        try:
            got = connection.execute(
                text("SELECT GET_LOCK(:name, :wait)"), {"name": mysql_lock_name(name), "wait": wait_seconds}
            ).scalar()
        except Exception:
            connection.close()
            raise
        if got != 1:
            connection.close()
            return None
        return MySqlLockHandle(name, connection)
