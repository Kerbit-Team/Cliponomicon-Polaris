"""What kind of image an avatar is, told by its first bytes: the upload's content type is not trusted."""

UNKNOWN_IMAGE = "application/octet-stream"


def avatar_media_type(image: bytes) -> str:
    """JPEG, PNG, GIF or WebP; ``UNKNOWN_IMAGE`` for anything else."""
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if image.startswith(b"RIFF") and image[8:12] == b"WEBP":
        return "image/webp"
    return UNKNOWN_IMAGE
