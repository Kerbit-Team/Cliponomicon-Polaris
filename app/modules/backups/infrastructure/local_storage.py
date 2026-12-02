"""``BackupStorage`` over folders mounted in the worker (decision 38a; remote destinations come later)."""

import hashlib
import os
import uuid
from pathlib import Path

from app.modules.backups.domain.ports import BackupStorage, BackupStorageError
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

CHUNK = 1024 * 1024


class LocalBackupStorage(BackupStorage):
    def check_writable(self, folder: str) -> None:
        root = Path(folder)
        if not root.is_dir():
            raise BackupStorageError(f"La carpeta {folder} no existe en el worker: hay que montarla en el contenedor")
        probe = root / f".polaris-check-{uuid.uuid4().hex}"
        try:
            with open(probe, "wb") as handle:
                handle.write(b"ok")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as error:
            raise BackupStorageError(f"No se puede escribir en {folder}: {error.strerror or error}") from error
        finally:
            probe.unlink(missing_ok=True)

    def prepare(self, folder: str, relative_path: str) -> Path:
        root = Path(folder).resolve()
        target = (root / relative_path).resolve()
        if root not in target.parents:
            raise BackupStorageError(f"Ruta fuera del destino: {relative_path}")
        if not root.is_dir():
            raise BackupStorageError(f"La carpeta {folder} no existe en el worker: hay que montarla en el contenedor")
        if target.exists():
            raise BackupStorageError(f"Ya existe {target}: no se sobrescribe una copia")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def describe(self, path: Path) -> tuple[int, str]:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK), b""):
                digest.update(chunk)
        return path.stat().st_size, digest.hexdigest()

    def remove(self, path: str) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as error:
            logger.warning("Backup file not removed path=%s error=%s", path, error)
