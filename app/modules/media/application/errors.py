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
