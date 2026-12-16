"""What each clip takes on disk, in SQL (B-077)."""

import io
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.modules.videos.domain.ports import VideoListFilters
from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
from app.modules.videos.infrastructure.models import VideoModel
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork

LAST_EDIT = datetime(2026, 1, 2, 3, 4, 5)


def _clip(session, owner, title: str) -> UUID:
    model = VideoModel(
        owner_id=owner.id, title=title, description="", original_filename="c.mp4", edited=False, updated_at=LAST_EDIT
    )
    session.add(model)
    session.commit()
    return UUID(model.id)


@pytest.mark.db
def test_the_sizes_add_up_and_sort_the_clips_without_touching_their_date(session, read, owner) -> None:
    clips, videos = SqlAlchemyClipProcessing(session), SqlAlchemyVideoRepository(session)
    assert videos.storage_totals() == (0, 0)
    small, big, _unmeasured = (_clip(session, owner, title) for title in ("small", "big", "unmeasured"))
    sizes = {small: 10, big: 5_000_000_000}  # past what 32 bits hold

    assert all(clips.measure_files(clip, sizes.get) for clip in sizes)
    assert clips.measure_files(uuid4(), sizes.get) is False  # no such clip
    SqlAlchemyUnitOfWork(session).commit()

    assert videos.storage_totals() == (5_000_000_010, 1)
    for direction, order in (("desc", ["big", "small", "unmeasured"]), ("asc", ["small", "big", "unmeasured"])):
        filters = VideoListFilters(sort_by="storage_bytes", sort_direction=direction)
        assert [video.title for video in videos.list_visible(filters=filters, limit=9, offset=0).items] == order
    assert set(read(select(VideoModel.updated_at))) == {LAST_EDIT}


@pytest.mark.db
def test_the_command_measures_the_clips_that_already_existed(session, session_factory, read, owner, tmp_path, monkeypatch) -> None:
    from app.bootstrap.cli import main
    from app.modules.accounts.entrypoints.cli import ConsoleIO
    from app.modules.media import wiring
    from app.modules.media.infrastructure.video_storage import LocalVideoStorage

    clip = _clip(session, owner, "old")
    folder = tmp_path / "storage" / "originals" / str(clip)
    folder.mkdir(parents=True)
    (folder / "original.mp4").write_bytes(b"x" * 321)
    monkeypatch.setattr(wiring, "get_video_storage", lambda: LocalVideoStorage(str(tmp_path / "storage")))
    terminal = ConsoleIO(stdin=io.StringIO(), stdout=io.StringIO(), stderr=io.StringIO())

    assert main(["media", "measure-files"], terminal, session_factory) == 0

    assert "Clips measured: 1." in terminal.stdout.getvalue()
    assert read(select(VideoModel.storage_bytes)) == [321]
