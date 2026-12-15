"""What the dump tools of every engine share: running a program through gzip and telling whose dump a file is."""

import gzip
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from app.modules.backups.domain.ports import DatabaseBackupError

CHUNK = 1024 * 1024

# How each program signs its dumps, in the first lines.
SIGNATURES = {
    "MySQL": b"-- MySQL dump ",
    "MariaDB": b"-- MariaDB dump ",
    "PostgreSQL": b"-- PostgreSQL database dump",
}


def require_program(program: str) -> None:
    if shutil.which(program) is None:
        raise DatabaseBackupError(f"No está instalado «{program}» en el worker")


def require_dump_of(engine: str, source: Path) -> None:
    """Raises DatabaseBackupError unless ``source`` is a dump of ``engine``."""
    try:
        with gzip.open(source, "rb") as reader:
            head = reader.read(4096)
    except (OSError, EOFError) as error:
        raise DatabaseBackupError(f"No se pudo leer el volcado {source}: {error}") from error
    found = next((name for name, signature in SIGNATURES.items() if signature in head), None)
    if found is None:
        raise DatabaseBackupError(f"No se reconoce el volcado {source}")
    if found != engine:
        raise DatabaseBackupError(f"El volcado {source} es de {found} y esta instancia usa {engine}")


def dump_to(target: Path, command: list[str], env: Mapping[str, str] | None = None) -> None:
    """Write what ``command`` prints to ``target``, compressed, without keeping it in memory.

    Raises:
        DatabaseBackupError: the program exits with an error.
    """
    with tempfile.TemporaryFile() as errors, gzip.open(target, "wb") as out:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, env=env)
        try:
            assert process.stdout is not None
            for chunk in iter(lambda: process.stdout.read(CHUNK), b""):
                out.write(chunk)
            code = process.wait()
        finally:
            _stop(process)  # writing failed (a full disk): do not leave the program behind
        _require_success(command[0], code, errors)


def load_from(source: Path, command: list[str], env: Mapping[str, str] | None = None, *, first: bytes = b"") -> None:
    """Give ``first`` and then the decompressed ``source`` to ``command``.

    Raises:
        DatabaseBackupError: the file cannot be read or the program exits with an error.
    """
    try:
        with tempfile.TemporaryFile() as errors, gzip.open(source, "rb") as reader:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors, env=env
            )
            try:
                _feed(process, _chunks(first, reader))
                code = process.wait()
            finally:
                _stop(process)  # reading the dump failed: do not leave the program behind
            _require_success(command[0], code, errors)
    except (OSError, EOFError) as error:
        raise DatabaseBackupError(f"No se pudo leer el volcado {source}: {error}") from error


def _chunks(first: bytes, reader) -> Iterator[bytes]:
    if first:
        yield first
    yield from iter(lambda: reader.read(CHUNK), b"")


def _feed(process: subprocess.Popen, chunks: Iterable[bytes]) -> None:
    assert process.stdin is not None
    try:
        for chunk in chunks:
            process.stdin.write(chunk)
        process.stdin.close()
    except BrokenPipeError:
        pass  # the program stopped reading: its exit code and message say why


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.kill()
        process.wait()


def _require_success(program: str, code: int, errors) -> None:
    if code == 0:
        return
    errors.seek(0)
    message = errors.read(500).decode("utf-8", "replace").strip()
    raise DatabaseBackupError(f"{program} terminó con el código {code}: {message}")
