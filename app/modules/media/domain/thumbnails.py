"""Changing a clip's thumbnail (B-074, decision 36): an instant of the clip, or an image someone uploads."""

from enum import StrEnum

MAX_THUMBNAIL_WIDTH = 1280  # an uploaded image is scaled down to this width, never up
# FFmpeg finds no frame at the very end of a clip: an instant is kept this far before it.
END_MARGIN_SECONDS = 0.1


def thumbnail_file(video_id) -> str:
    """Where a clip's thumbnail lives, under the storage: always the same file, replaced in place."""
    return f"thumbnails/{video_id}/thumbnail.jpg"


class ThumbnailStatus(StrEnum):
    READY = "ready"
    PENDING = "pending"  # a change is on its way; the previous thumbnail is still served
    FAILED = "failed"  # the last change failed; the previous thumbnail is still served


class ThumbnailError(Exception):
    """A change that will not work if tried again (permanent); ``str`` is the short Spanish reason shown."""


def image_type(head: bytes) -> str | None:
    """The image type of a file from its first bytes: JPEG, PNG or WebP; ``None`` for anything else."""
    # By the first bytes: the declared content type is not trusted.
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def frame_instant(at_seconds: float, duration_seconds: float | None) -> float:
    """The instant FFmpeg is asked for: ``at_seconds``, kept inside the clip.

    Why it exists:
        A clip of 1 s or less has no frame at second 1 (B-128), and none at
        its exact end either. The default instant of «Configuración» may be
        longer than a short clip, so it is kept inside too; an instant chosen
        by a person is validated before (0 to the duration).
    """
    if duration_seconds is None or duration_seconds <= 0:
        return max(at_seconds, 0.0)
    return max(0.0, min(at_seconds, duration_seconds - END_MARGIN_SECONDS))
