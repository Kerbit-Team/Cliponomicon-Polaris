import pytest

from app.modules.accounts.domain.avatars import UNKNOWN_IMAGE, avatar_media_type


@pytest.mark.unit
@pytest.mark.parametrize(
    ("image", "media_type"),
    [
        (b"\xff\xd8\xff\xe0rest", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\nrest", "image/png"),
        (b"GIF87a rest", "image/gif"),
        (b"GIF89a rest", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", UNKNOWN_IMAGE),
        (b"<svg onload=alert(1)>", UNKNOWN_IMAGE),
        (b"", UNKNOWN_IMAGE),
    ],
)
def test_the_type_comes_from_the_first_bytes(image, media_type) -> None:
    assert avatar_media_type(image) == media_type
