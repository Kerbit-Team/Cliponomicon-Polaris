import hashlib
import math

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from app.shared.domain.locks import DistributedLock, LockHandle
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

LOCK_PREFIX = "cliponomicon:"
LOCK_NOT_AVAILABLE = "55P03"  # what PostgreSQL answers when ``lock_timeout`` runs out

_IS_MINE = text(
    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted AND pid = pg_backend_pid()"
    " AND objsubid = 1 AND ((classid::bigint << 32) | objid::bigint) = :key)"
)


def postgres_lock_key(name: str) -> int:
    """The 64-bit number that stands for the name: advisory locks have numbers, not names."""
    digest = hashlib.sha256(f"{LOCK_PREFIX}{name}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


class PostgresLockHandle(LockHandle):
    def __init__(self, name: str, connection: Connection) -> None:
        self.name = name
        self._connection: Connection | None = connection

    def is_held(self) -> bool:
        if self._connection is None:
            return False
        try:
            return bool(self._connection.execute(_IS_MINE, {"key": postgres_lock_key(self.name)}).scalar())
        except Exception:
            logger.warning("Lost the connection of a held lock lock=%s", self.name)
            return False

    def release(self) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            return
        try:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": postgres_lock_key(self.name)})
        except Exception:
            # The connection is gone, and with it the lock.
            logger.warning("Could not release a lock; its connection is closed anyway lock=%s", self.name)
        finally:
            connection.close()


class PostgresDistributedLock(DistributedLock):
    """A session advisory lock on a connection of its own.

    The lock belongs to that connection: closing it, or the process dying,
    frees the lock. It needs a direct connection or a pooler in session mode:
    PgBouncer in transaction mode gives each statement another connection.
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
            got = self._take(connection, postgres_lock_key(name), wait_seconds)
        except Exception:
            connection.close()
            raise
        if not got:
            connection.close()
            return None
        return PostgresLockHandle(name, connection)

    @staticmethod
    def _take(connection: Connection, key: int, wait_seconds: float) -> bool:
        if wait_seconds <= 0:
            return bool(connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar())
        milliseconds = max(1, math.ceil(wait_seconds * 1000))  # 0 would wait for ever
        connection.execute(text("SELECT set_config('lock_timeout', :wait, false)"), {"wait": f"{milliseconds}ms"})
        try:
            connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE:
                return False
            raise
        return True
