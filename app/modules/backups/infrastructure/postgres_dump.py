"""``DatabaseBackupTool`` for PostgreSQL, with ``pg_dump`` and ``psql`` (decision 38b, B-096)."""

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy.engine import make_url

from app.modules.backups.domain.ports import DatabaseBackupTool
from app.modules.backups.infrastructure.native_dump import dump_to, load_from, require_dump_of, require_program

# Goes before the dump, in its same transaction. Extensions stay: the dump creates them only if they are missing,
# and they may belong to another user. A table still in use gives an error after a minute instead of waiting for ever.
DROP_EVERYTHING = b"""
SET lock_timeout = '60s';
DO $polaris$
DECLARE
    item record;
BEGIN
    FOR item IN
        SELECT format('%I.%I', n.nspname, c.relname) AS name,
               CASE c.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'S' THEN 'SEQUENCE'
                              ELSE 'TABLE' END AS kind
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = current_schema() AND c.relkind IN ('v', 'm', 'r', 'p', 'S')
          AND NOT EXISTS (SELECT 1 FROM pg_depend d
                          WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
        ORDER BY c.relkind = 'S', c.relkind IN ('r', 'p')
    LOOP
        EXECUTE format('DROP %s IF EXISTS %s CASCADE', item.kind, item.name);
    END LOOP;
    FOR item IN
        SELECT format('%I.%I', n.nspname, c.collname) AS name
        FROM pg_collation c JOIN pg_namespace n ON n.oid = c.collnamespace
        WHERE n.nspname = current_schema()
    LOOP
        EXECUTE format('DROP COLLATION IF EXISTS %s CASCADE', item.name);
    END LOOP;
END
$polaris$;
"""


class PostgresDumpTool(DatabaseBackupTool):
    def __init__(self, database_url: str, program: str = "pg_dump", client: str = "psql") -> None:
        self.url = make_url(database_url)
        self.program = program
        self.client = client

    def dump(self, target: Path) -> None:
        """Stream ``pg_dump`` through gzip into ``target``.

        Why it exists:
            ``pg_dump`` reads everything as it was at one moment and does not
            stop the instance. Owners and grants are left out, so the copy can
            be loaded by another user; comments too, because only the owner of
            an extension may write them.

        Raises:
            DatabaseBackupError: the program is missing or exits with an error.
        """
        require_program(self.program)
        with self._connection() as env:
            dump_to(target, [self.program, "--no-owner", "--no-privileges", "--no-comments", "--encoding=UTF8"], env)

    def check(self, source: Path) -> None:
        require_dump_of("PostgreSQL", source)

    def load(self, source: Path) -> None:
        """Drop every table and load the dump, in one transaction.

        Why it exists:
            A table added by a later migration is not in the dump and would
            make the migrations fail, so everything goes first. PostgreSQL can
            undo that too: if the dump fails, the database stays as it was.

        Raises:
            DatabaseBackupError: the client is missing or exits with an error.
        """
        require_program(self.client)
        with self._connection() as env:
            command = [self.client, "-X", "--quiet", "--single-transaction", "--set=ON_ERROR_STOP=1"]
            load_from(source, command, env, first=DROP_EVERYTHING)

    @contextmanager
    def _connection(self) -> Iterator[dict[str, str]]:
        """The environment the programs connect with; the password goes in a file only this process can read."""
        host, port = self.url.host or "localhost", str(self.url.port or 5432)
        user, database = self.url.username or "", self.url.database or ""
        descriptor, path = tempfile.mkstemp(suffix=".pgpass")
        try:
            with os.fdopen(descriptor, "w") as handle:  # mkstemp creates it with mode 0600
                handle.write(pgpass_line(host, port, database, user, str(self.url.password or "")))
            env = {name: value for name, value in os.environ.items() if not name.startswith("PG")}
            env |= {"PGHOST": host, "PGPORT": port, "PGUSER": user, "PGDATABASE": database, "PGPASSFILE": path}
            for option in ("sslmode", "sslrootcert"):
                value = self.url.query.get(option)
                if isinstance(value, str):
                    env[f"PG{option.upper()}"] = value
            yield env
        finally:
            os.unlink(path)


def pgpass_line(*fields: str) -> str:
    """One line of a password file: ``host:port:database:user:password``, with ``:`` and backslashes escaped."""
    return ":".join(field.replace("\\", "\\\\").replace(":", "\\:") for field in fields) + "\n"
