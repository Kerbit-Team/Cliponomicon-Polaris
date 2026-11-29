from dataclasses import dataclass


class VideoUploadError(Exception):
    pass


class VideoFileEmptyError(VideoUploadError):
    pass


@dataclass
class VideoFileTooLargeError(VideoUploadError):
    size_bytes: int | None = None
    limit_bytes: int | None = None


@dataclass
class VideoFileTooSmallError(VideoUploadError):
    size_bytes: int | None = None
    limit_bytes: int | None = None


class VideoDurationTooLongError(VideoUploadError):
    pass


class VideoDurationTooShortError(VideoUploadError):
    pass


class VideoUnsupportedMimeTypeError(VideoUploadError):
    pass


class ImageTooLargeError(Exception):
    """An uploaded thumbnail is over the maximum of «Configuración» › Miniaturas."""

    def __init__(self, limit_bytes: int) -> None:
        super().__init__(f"Image is too large (max {limit_bytes} bytes)")
        self.limit_bytes = limit_bytes


class UnsupportedImageError(Exception):
    """An uploaded thumbnail is not JPEG, PNG or WebP by its first bytes."""

    def __init__(self) -> None:
        super().__init__("Image must be JPEG, PNG or WebP")
