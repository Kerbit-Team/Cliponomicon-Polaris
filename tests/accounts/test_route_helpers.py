import pytest

from app.modules.accounts.entrypoints.user_routes import (
    _detect_image_media_type,
    _fields_set,
)
from app.modules.accounts.entrypoints.user_schemas import UserUpdateRequest


@pytest.mark.unit
@pytest.mark.parametrize(
    ("image", "expected_media_type"),
    [
        (b"\xff\xd8\xff\xe0jpeg-data", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\npng-data", "image/png"),
        (b"GIF87agif-data", "image/gif"),
        (b"GIF89agif-data", "image/gif"),
        (b"RIFFxxxxWEBPwebp-data", "image/webp"),
        (b"plain-bytes", "application/octet-stream"),
    ],
)
def test_detect_image_media_type(
    image: bytes,
    expected_media_type: str,
) -> None:
    assert _detect_image_media_type(image) == expected_media_type


@pytest.mark.unit
def test_fields_set_returns_only_sent_fields() -> None:
    request = UserUpdateRequest(display_name=None, bio="new bio")

    assert _fields_set(request) == {"display_name", "bio"}

