"""``BackupStorage`` over folders mounted in the worker (decision 38a; remote destinations come later)."""

import gzip
import hashlib
import os
import shutil
import uuid
import zlib
from pathlib import Path

from app.modules.backups.domain.ports import BackupStorage, BackupStorageError
from app.modules.backups.domain.videos import SourceFile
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
        target = _inside(folder, relative_path)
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

    def prepare_folder(self, folder: str, relative_path: str) -> Path:
        target = _inside(folder, relative_path)
        if target.exists():
            raise BackupStorageError(f"Ya existe {target}: no se sobrescribe una copia")
        target.mkdir(parents=True)
        return target

    def list_files(self, root: str, folders: tuple[str, ...]) -> list[SourceFile]:
        base = Path(root)
        if not base.is_dir():
            raise BackupStorageError(f"No existe el almacenamiento de vídeos {root}")
        found = []
        for folder in folders:
            for directory, _subdirs, names in os.walk(base / folder):
                for name in names:
                    path = Path(directory) / name
                    stat = path.lstat()
                    if path.is_symlink() or not path.is_file():
                        continue
                    found.append(SourceFile(path.relative_to(base).as_posix(), stat.st_size, stat.st_mtime_ns))
        return sorted(found, key=lambda source: source.path)

    def copy_file(self, root: str, relative_path: str, target_folder: Path) -> str:
        source = Path(root) / relative_path
        target = target_folder / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with open(source, "rb") as reader, open(target, "wb") as writer:
            for chunk in iter(lambda: reader.read(CHUNK), b""):
                digest.update(chunk)
                writer.write(chunk)
        stat = source.stat()
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        return digest.hexdigest()

    def write_text(self, path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")

    def read_text(self, path: str) -> str:
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError as error:
            raise BackupStorageError(f"No se puede leer {path}: {error.strerror or error}") from error

    def remove_folder(self, path: str) -> None:
        folder = Path(path)
        shutil.rmtree(folder, ignore_errors=True)
        if folder.exists():
            logger.warning("Backup folder not fully removed path=%s", path)
            return
        try:
            folder.parent.rmdir()  # the chain folder, once its last copy is gone
        except OSError:
            pass  # not empty, or already gone

    def exists(self, path: str) -> bool:
        return Path(path).exists()

    def list_folders(self, path: str) -> list[str]:
        folder = Path(path)
        if not folder.is_dir():
            return []
        return sorted(str(child) for child in folder.iterdir() if child.is_dir() and not child.is_symlink())

    def check_gzip(self, path: str) -> None:
        try:
            with gzip.open(path, "rb") as reader:
                while reader.read(CHUNK):
                    pass
        except (OSError, EOFError, zlib.error) as error:
            raise BackupStorageError(f"El fichero {path} está dañado o no se puede leer: {error}") from error


def _inside(folder: str, relative_path: str) -> Path:
    root = Path(folder).resolve()
    target = (root / relative_path).resolve()
    if root not in target.parents:
        raise BackupStorageError(f"Ruta fuera del destino: {relative_path}")
    if not root.is_dir():
        raise BackupStorageError(f"La carpeta {folder} no existe en el worker: hay que montarla en el contenedor")
    return target
