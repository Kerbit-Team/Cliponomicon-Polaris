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
    def __init__(self, database_url: str, program: str = "mysqldump") -> None:
        self.url = make_url(database_url)
        self.program = program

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
