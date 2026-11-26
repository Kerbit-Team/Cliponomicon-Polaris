import io
from uuid import uuid4

import pytest

from app.modules.media.application.errors import (
    VideoDurationTooLongError,
    VideoDurationTooShortError,
    VideoFileTooLargeError,
    VideoFileTooSmallError,
    VideoUnsupportedMimeTypeError,
)
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.modules.media.public import UploadSettings

MB = 1024 * 1024


def storage(tmp_path, monkeypatch, *, duration: float | None = 10.0, **limits) -> LocalVideoStorage:
    defaults = {"min_size_mb": None, "max_size_mb": None, "min_duration_seconds": None, "max_duration_seconds": None}
    result = LocalVideoStorage(str(tmp_path), limits=UploadSettings(**{**defaults, **limits}))
    monkeypatch.setattr(result, "_probe_duration_seconds", lambda path: duration)
    return result


def save(target: LocalVideoStorage, size: int, content_type: str = "video/mp4"):
    video_id = uuid4()
    target.save_original(
        video_id=video_id, original_filename="clip.mp4", content_type=content_type, file=io.BytesIO(b"x" * size)
    )
    return video_id


@pytest.mark.unit
def test_no_limits_accepts_any_size_and_duration(tmp_path, monkeypatch) -> None:
    target = storage(tmp_path, monkeypatch, duration=99999)

    video_id = save(target, 3 * MB)

    assert target.get_original_path(video_id) is not None


@pytest.mark.unit
def test_minimum_size(tmp_path, monkeypatch) -> None:
    target = storage(tmp_path, monkeypatch, min_size_mb=1)

    with pytest.raises(VideoFileTooSmallError) as error:
        save(target, 100)
    assert (error.value.size_bytes, error.value.limit_bytes) == (100, MB)
    assert not any((tmp_path / "originals").iterdir())
    save(target, MB)


@pytest.mark.unit
def test_maximum_size(tmp_path, monkeypatch) -> None:
    target = storage(tmp_path, monkeypatch, max_size_mb=1)

    with pytest.raises(VideoFileTooLargeError):
        save(target, MB + 1)
    save(target, MB)


@pytest.mark.unit
def test_minimum_and_maximum_duration(tmp_path, monkeypatch) -> None:
    with pytest.raises(VideoDurationTooShortError):
        save(storage(tmp_path, monkeypatch, duration=2, min_duration_seconds=5), 10)
    with pytest.raises(VideoDurationTooLongError):
        save(storage(tmp_path, monkeypatch, duration=61, max_duration_seconds=60), 10)
    save(storage(tmp_path, monkeypatch, duration=30, min_duration_seconds=5, max_duration_seconds=60), 10)


@pytest.mark.unit
def test_duration_is_not_probed_without_duration_limits(tmp_path, monkeypatch) -> None:
    target = storage(tmp_path, monkeypatch)
    monkeypatch.setattr(target, "_probe_duration_seconds", lambda path: pytest.fail("ffprobe should not run"))

    save(target, 10)


@pytest.mark.unit
def test_allowed_types_come_from_settings(tmp_path, monkeypatch) -> None:
    target = storage(tmp_path, monkeypatch, allowed_mime_types=["video/quicktime"])

    with pytest.raises(VideoUnsupportedMimeTypeError):
        save(target, 10, "video/mp4")
    save(target, 10, "video/quicktime")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("content_type", "filename", "suffix"),
    [
        ("video/mp4", "clip.mp4", ".mp4"),
        ("video/webm", "clip.mp4", ".webm"),  # the type decides
        ("video/quicktime", "clip.MOV", ".mov"),
        ("video/x-matroska", "clip", ".mkv"),
        ("video/x-unknown", "clip.Flv", ".flv"),  # unknown type: the name's extension
        ("video/x-unknown", "../../evil.sh;rm", ".mp4"),  # nothing safe: the last resort
    ],
)
def test_the_original_keeps_an_extension_that_matches_its_type(tmp_path, monkeypatch, content_type, filename, suffix):
    """B-116: before, everything that was not WebM was saved as .mp4."""
    allowed = ["video/mp4", "video/webm", "video/quicktime", "video/x-matroska", "video/x-unknown"]
    target = storage(tmp_path, monkeypatch, allowed_mime_types=allowed)
    video_id = uuid4()

    target.save_original(video_id=video_id, original_filename=filename, content_type=content_type, file=io.BytesIO(b"x"))

    assert target.get_original_path(video_id).name == f"original{suffix}"
