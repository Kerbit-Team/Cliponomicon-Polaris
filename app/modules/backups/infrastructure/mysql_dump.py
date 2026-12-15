"""``DatabaseBackupTool`` for MySQL, with Oracle's ``mysqldump``, and for MariaDB, with its own (decision 38b, B-096)."""

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy.engine import make_url

from app.modules.backups.domain.ports import DatabaseBackupError, DatabaseBackupTool
from app.modules.backups.infrastructure.native_dump import dump_to, load_from, require_dump_of, require_program


class MysqlDumpTool(DatabaseBackupTool):
    engine = "MySQL"
    dump_options: tuple[str, ...] = ("--set-gtid-purged=OFF",)
    client_options: tuple[str, ...] = ()  # lines of the options file, for both programs

    def __init__(self, database_url: str, program: str = "mysqldump", client: str = "mysql") -> None:
        self.url = make_url(database_url)
        self.program = program
        self.client = client

    def dump(self, target: Path) -> None:
        """Stream ``mysqldump`` through gzip into ``target``.

        Why it exists:
            ``--single-transaction`` gives a consistent copy of InnoDB tables
            without locking them, so the instance keeps working. The password
            goes in a temporary options file readable only by this process,
            never on the command line, where ``ps`` would show it.
            ``--no-tablespaces`` avoids needing the PROCESS privilege; routines
            and events are left out because the app creates none.

        Raises:
            DatabaseBackupError: the program is missing or exits with an error.
        """
        require_program(self.program)
        with self._options_file() as options:
            command = [
                self.program,
                f"--defaults-extra-file={options}",
                "--single-transaction",
                "--no-tablespaces",
                "--triggers",
                *self.dump_options,
                "--hex-blob",
                "--default-character-set=utf8mb4",
                self.url.database or "",
            ]
            dump_to(target, command)

    def check(self, source: Path) -> None:
        require_dump_of(self.engine, source)

    def load(self, source: Path) -> None:
        """Drop every table, then stream the dump through ``mysql``.

        Why it exists:
            The dump recreates its own tables, but a table added by a later
            migration would stay and make the migrations fail, so every table
            and view goes first. The password goes in an options file, as in
            ``dump``.

        Raises:
            DatabaseBackupError: the client is missing, a table cannot be dropped or ``mysql`` exits with an error.
        """
        require_program(self.client)
        self._drop_everything()
        with self._options_file() as options:
            command = [
                self.client,
                f"--defaults-extra-file={options}",
                "--default-character-set=utf8mb4",
                self.url.database or "",
            ]
            load_from(source, command)

    def _drop_everything(self) -> None:
        from sqlalchemy import create_engine
        from sqlalchemy.exc import SQLAlchemyError
        from sqlalchemy.pool import NullPool

        engine = create_engine(self.url, poolclass=NullPool)
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=0")
                found = connection.exec_driver_sql(
                    "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"
                ).all()
                for name, kind in found:
                    quoted = "`" + str(name).replace("`", "``") + "`"
                    what = "VIEW" if kind == "VIEW" else "TABLE"
                    connection.exec_driver_sql(f"DROP {what} IF EXISTS {quoted}")
        except SQLAlchemyError as error:
            raise DatabaseBackupError(f"No se pudieron borrar las tablas: {type(error).__name__}") from error
        finally:
            engine.dispose()

    @contextmanager
    def _options_file(self) -> Iterator[str]:
        descriptor, path = tempfile.mkstemp(suffix=".cnf")
        try:
            with os.fdopen(descriptor, "w") as handle:  # mkstemp creates it with mode 0600
                text = options_file_text(self.url.username, self.url.password, self.url.host, self.url.port)
                handle.write(text + "".join(f"{line}\n" for line in self.client_options))
            yield path
        finally:
            os.unlink(path)


class MariadbDumpTool(MysqlDumpTool):
    """The same with MariaDB's programs: ``mysqldump`` from Oracle does not understand a MariaDB server.

    Since 11.4 they demand a certificate they can verify. The app connects
    without that demand, so here TLS is also used only if the server has it.
    """

    engine = "MariaDB"
    dump_options = ()
    client_options = ("skip-ssl-verify-server-cert",)

    def __init__(self, database_url: str, program: str = "mariadb-dump", client: str = "mariadb") -> None:
        super().__init__(database_url, program, client)


def options_file_text(user: str | None, password: str | None, host: str | None, port: int | None) -> str:
    r"""The ``[client]`` group of a MySQL options file.

    Why it exists:
        In an options file ``#`` starts a comment and backslashes are escapes,
        so a password with them would be cut or changed. Each value goes
        between double quotes, with ``\\`` and ``\"`` escaped.
    """
    def quoted(value: object) -> str:
        return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'

    lines = ["[client]", f"user={quoted(user or '')}", f"password={quoted(password or '')}",
             f"host={quoted(host or 'localhost')}", f"port={port or 3306}"]
    return "\n".join(lines) + "\n"
