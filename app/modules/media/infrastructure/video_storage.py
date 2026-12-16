import mimetypes
import re
import shutil
import subprocess
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.modules.media.application.errors import (
    VideoDurationTooLongError,
    VideoDurationTooShortError,
    VideoFileEmptyError,
    VideoFileTooLargeError,
    VideoFileTooSmallError,
    VideoUnsupportedMimeTypeError,
    ImageTooLargeError,
    UnsupportedImageError,
)
from app.modules.media.public import VIDEO_BACKUP_FOLDERS, UploadSettings
from app.modules.media.domain.ports import VideoStorage
from app.modules.media.domain.media import VideoVariantType
from app.modules.media.domain.thumbnails import image_type, thumbnail_file
from config.settings import settings


# A dot and up to five letters or digits: nothing that could leave the folder or look like a script.
SAFE_SUFFIX = re.compile(r"\.[a-z0-9]{1,5}")
# Fixed answers for the usual video types; system mime files must not change them.
VIDEO_SUFFIXES = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "video/x-m4v": ".m4v",
    "video/mpeg": ".mpg",
    "video/ogg": ".ogv",
    "video/3gpp": ".3gp",
}
# Python's own table only (the module functions also read the system files).
_BUILTIN_TYPES = mimetypes.MimeTypes()


class LocalVideoStorage(VideoStorage):
    chunk_size = 1024 * 1024

    def __init__(self, root_path: str | None = None, limits: UploadSettings | None = None) -> None:
        self.root_path = Path(root_path or settings.video_storage_path)
        # Limits come from the backoffice (UploadSettings), passed in by media/wiring.py per request.
        self.limits = limits or UploadSettings()

    def save_original(
        self,
        *,
        video_id: UUID,
        original_filename: str,
        content_type: str | None,
        file: BinaryIO,
    ) -> None:
        self._validate_content_type(content_type)
        video_dir = self.root_path / "originals" / str(video_id)
        video_dir.mkdir(parents=True, exist_ok=True)
        target_path = video_dir / f"original{self._file_suffix(original_filename, content_type)}"

        bytes_written = 0
        try:
            with target_path.open("wb") as target:
                while chunk := file.read(self.chunk_size):
                    bytes_written += len(chunk)
                    if self._is_too_large(bytes_written):
                        raise VideoFileTooLargeError(
                            size_bytes=bytes_written,
                            limit_bytes=self.limits.max_size_bytes,
                        )
                    target.write(chunk)

            if bytes_written == 0:
                raise VideoFileEmptyError()
            if self.limits.min_size_bytes is not None and bytes_written < self.limits.min_size_bytes:
                raise VideoFileTooSmallError(size_bytes=bytes_written, limit_bytes=self.limits.min_size_bytes)

            self._validate_duration(target_path)
        except Exception:
            shutil.rmtree(video_dir, ignore_errors=True)
            raise

    def delete_original(self, video_id: UUID) -> None:
        shutil.rmtree(self.root_path / "originals" / str(video_id), ignore_errors=True)

    def delete_video_files(self, video_id: UUID) -> None:
        for folder in ("originals", "variants", "thumbnails", "processing_tmp", "thumbnail_uploads", "thumbnail_tmp"):
            path = self.root_path / folder / str(video_id)
            if path.exists():
                shutil.rmtree(path)

    def delete_processing_outputs(self, video_id: UUID) -> None:
        for folder in ("variants", "thumbnails", "processing_tmp"):
            path = self.root_path / folder / str(video_id)
            if path.exists():
                shutil.rmtree(path)

    def size_of(self, video_id: UUID) -> int:
        size = 0
        for folder in VIDEO_BACKUP_FOLDERS:
            for path in (self.root_path / folder / str(video_id)).glob("*"):
                try:
                    size += path.stat().st_size
                except FileNotFoundError:
                    pass  # replaced or deleted meanwhile; who did it measures again
        return size

    def free_bytes(self) -> int | None:
        try:
            return shutil.disk_usage(self.root_path).free
        except OSError:
            return None

    def get_original_path(self, video_id: UUID) -> Path | None:
        original_dir = self.root_path / "originals" / str(video_id)
        return self._first_existing(original_dir.glob("original.*"))

    def get_variant_path(self, video_id: UUID, variant_type: VideoVariantType) -> Path | None:
        variant_path = self.root_path / "variants" / str(video_id) / f"{variant_type.value}.mp4"
        if variant_path.exists() and variant_path.is_file():
            return variant_path

        return None

    def get_thumbnail_path(self, video_id: UUID) -> Path | None:
        thumbnail_path = self.root_path / "thumbnails" / str(video_id) / "thumbnail.jpg"
        if thumbnail_path.exists() and thumbnail_path.is_file():
            return thumbnail_path

        return None

    def save_thumbnail_upload(self, video_id: UUID, request_id: UUID, file: BinaryIO, max_bytes: int) -> str:
        head = file.read(16)
        if image_type(head) is None:
            raise UnsupportedImageError()
        folder = self.root_path / "thumbnail_uploads" / str(video_id)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / str(request_id)
        written = len(head)
        try:
            with target.open("wb") as output:
                output.write(head)
                while chunk := file.read(self.chunk_size):
                    written += len(chunk)
                    if written > max_bytes:
                        raise ImageTooLargeError(max_bytes)
                    output.write(chunk)
            if written > max_bytes:
                raise ImageTooLargeError(max_bytes)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return self._relative(target)

    def upload_path(self, upload: str) -> Path | None:
        path = (self.root_path / upload).resolve()
        uploads = (self.root_path / "thumbnail_uploads").resolve()
        if uploads not in path.parents or not path.is_file():
            return None  # never a file outside the uploads folder
        return path

    def thumbnail_work_path(self, video_id: UUID, request_id: UUID) -> Path:
        folder = self.root_path / "thumbnail_tmp" / str(video_id) / str(request_id)
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        return folder / "thumbnail.jpg"

    def install_thumbnail(self, video_id: UUID, made: Path) -> str:
        target = self.root_path / thumbnail_file(video_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        made.replace(target)  # one rename: a request for the thumbnail sees the old file or the new one
        return self._relative(target)

    def discard_thumbnail_work(self, video_id: UUID, request_id: UUID, upload: str | None) -> None:
        shutil.rmtree(self.root_path / "thumbnail_tmp" / str(video_id) / str(request_id), ignore_errors=True)
        if upload is not None and (path := self.upload_path(upload)) is not None:
            path.unlink(missing_ok=True)

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.root_path).as_posix()

    def _validate_content_type(self, content_type: str | None) -> None:
        if content_type not in self.limits.allowed_mime_types:
            raise VideoUnsupportedMimeTypeError()

    def _is_too_large(self, bytes_written: int) -> bool:
        return self.limits.max_size_bytes is not None and bytes_written > self.limits.max_size_bytes

    def _validate_duration(self, path: Path) -> None:
        if self.limits.min_duration_seconds is None and self.limits.max_duration_seconds is None:
            return
        duration = self._probe_duration_seconds(path)
        if duration is None:
            return

        if self.limits.max_duration_seconds is not None and duration > self.limits.max_duration_seconds:
            raise VideoDurationTooLongError()
        if self.limits.min_duration_seconds is not None and duration < self.limits.min_duration_seconds:
            raise VideoDurationTooShortError()

    def _probe_duration_seconds(self, path: Path) -> float | None:
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                capture_output=True,
                check=True,
                text=True,
                timeout=15,
            )
        except (FileNotFoundError, subprocess.SubprocessError):
            return None

        try:
            return float(result.stdout.strip())
        except ValueError:
            return None

    def _file_suffix(self, original_filename: str, content_type: str | None) -> str:
        """Extension of the stored original, so a download keeps a sensible name (B-116).

        Why it exists:
            The accepted types are configurable, so not every clip is MP4 or
            WebM. The type (already validated) decides first; a short, plain
            extension from the file name comes next; MP4 is the last resort.
        """
        if content_type:
            media_type = content_type.split(";")[0].strip().lower()
            guessed = VIDEO_SUFFIXES.get(media_type) or _BUILTIN_TYPES.guess_extension(media_type)
            if guessed and SAFE_SUFFIX.fullmatch(guessed):
                return guessed
        suffix = Path(original_filename).suffix.lower()
        if SAFE_SUFFIX.fullmatch(suffix):
            return suffix
        return ".mp4"

    def _first_existing(self, paths) -> Path | None:
        for path in sorted(paths):
            if path.is_file():
                return path

        return None
