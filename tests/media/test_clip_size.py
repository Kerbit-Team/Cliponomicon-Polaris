"""What each clip takes on disk (B-077)."""

import pytest

from app.modules.media.application.measure_files import MeasureClipFiles
from app.modules.media.infrastructure.video_storage import LocalVideoStorage
from app.modules.videos.application.storage_use import ReadStorageUse
from app.shared.entrypoints.backoffice import size_text
from tests.factories import make_video
from tests.fakes import FakeClipProcessing, FakeUnitOfWork, FakeVideoRepository, FakeVideoStorage


def _write(root, clip_id, **sizes) -> None:
    for folder, size in sizes.items():
        path = root / folder / str(clip_id)
        path.mkdir(parents=True)
        (path / "file").write_bytes(b"x" * size)


@pytest.mark.unit
def test_a_clip_takes_its_original_its_variants_and_its_thumbnail(tmp_path) -> None:
    clip, other, empty = make_video(), make_video(), make_video()
    storage = LocalVideoStorage(str(tmp_path))
    _write(tmp_path, clip.id, originals=100, variants=20, thumbnails=3, processing_tmp=5000, thumbnail_uploads=5000)
    _write(tmp_path, other.id, originals=7)

    assert [storage.size_of(video.id) for video in (clip, other, empty)] == [123, 7, 0]
    assert storage.free_bytes() > 0
    assert LocalVideoStorage(str(tmp_path / "missing")).free_bytes() is None


@pytest.mark.unit
def test_measuring_every_clip_fills_the_total_and_can_be_repeated() -> None:
    videos, storage, uow = FakeVideoRepository([make_video(), make_video()]), FakeVideoStorage(), FakeUnitOfWork()
    first, second = videos.videos
    storage.sizes = {first: 100, second: 50}
    use, measure = ReadStorageUse(videos, storage), MeasureClipFiles(FakeClipProcessing(videos), storage, uow)

    before = use.execute()
    assert (before.used_bytes, before.unmeasured_clips) == (0, 2)
    assert measure.execute() == measure.execute() == 2
    assert (use.execute().used_bytes, use.execute().unmeasured_clips) == (150, 0)
    assert uow.commits == 4  # clip by clip: it can be cut short


@pytest.mark.unit
@pytest.mark.parametrize(
    ("size", "text"),
    [(None, ""), (0, "0 B"), (1023, "1023 B"), (1536, "1,5 KB"), (5 * 1024**3, "5,0 GB"), (3 * 1024**5, "3072,0 TB")],
)
def test_a_size_is_written_in_its_unit(size, text) -> None:
    assert size_text(size) == text
