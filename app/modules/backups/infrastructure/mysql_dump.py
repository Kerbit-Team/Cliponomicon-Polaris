"""``DatabaseBackupTool`` for MySQL with Oracle's ``mysqldump`` (decision 38b); MariaDB and PostgreSQL: B-096."""

import gzip
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from sqlalchemy.engine import make_url

from app.modules.backups.domain.ports import DatabaseBackupError, DatabaseBackupTool

CHUNK = 1024 * 1024


class MysqlDumpTool(DatabaseBackupTool):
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
        if shutil.which(self.program) is None:
            raise DatabaseBackupError(f"No está instalado «{self.program}» en el worker")
        options = self._options_file()
        try:
            command = [
                self.program,
                f"--defaults-extra-file={options}",
                "--single-transaction",
                "--no-tablespaces",
                "--triggers",
                "--set-gtid-purged=OFF",
                "--hex-blob",
                "--default-character-set=utf8mb4",
                self.url.database or "",
            ]
            with tempfile.TemporaryFile() as errors, gzip.open(target, "wb") as out:
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)
                try:
                    assert process.stdout is not None
                    for chunk in iter(lambda: process.stdout.read(CHUNK), b""):
                        out.write(chunk)
                    code = process.wait()
                finally:
                    if process.poll() is None:  # writing failed (a full disk): do not leave mysqldump behind
                        process.kill()
                        process.wait()
                errors.seek(0)
                message = errors.read(500).decode("utf-8", "replace").strip()
            if code != 0:
                raise DatabaseBackupError(f"mysqldump terminó con el código {code}: {message}")
        finally:
            os.unlink(options)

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
        if shutil.which(self.client) is None:
            raise DatabaseBackupError(f"No está instalado «{self.client}» en el worker")
        self._drop_everything()
        options = self._options_file()
        try:
            command = [
                self.client,
                f"--defaults-extra-file={options}",
                "--default-character-set=utf8mb4",
                self.url.database or "",
            ]
            with tempfile.TemporaryFile() as errors, gzip.open(source, "rb") as reader:
                process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
                try:
                    assert process.stdin is not None
                    try:
                        for chunk in iter(lambda: reader.read(CHUNK), b""):
                            process.stdin.write(chunk)
                        process.stdin.close()
                    except BrokenPipeError:
                        pass  # mysql stopped reading: its exit code and message say why
                    code = process.wait()
                finally:
                    if process.poll() is None:  # reading the dump failed: do not leave mysql behind
                        process.kill()
                        process.wait()
                errors.seek(0)
                message = errors.read(500).decode("utf-8", "replace").strip()
            if code != 0:
                raise DatabaseBackupError(f"mysql terminó con el código {code}: {message}")
        except (OSError, EOFError) as error:
            raise DatabaseBackupError(f"No se pudo leer el volcado {source}: {error}") from error
        finally:
            os.unlink(options)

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

    def _options_file(self) -> str:
        descriptor, path = tempfile.mkstemp(suffix=".cnf")
        with os.fdopen(descriptor, "w") as handle:  # mkstemp creates it with mode 0600
            handle.write(options_file_text(self.url.username, self.url.password, self.url.host, self.url.port))
        return path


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
