from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.catalog.application.read_catalog import ReadCatalog
from app.modules.catalog.domain.ports import VideoCategoryRepository, VideoTagRepository
from app.modules.catalog.infrastructure.repository import (
    SqlAlchemyVideoCategoryRepository,
    SqlAlchemyVideoTagRepository,
)
from app.modules.steam.wiring import get_steamgriddb_client  # noqa: F401 (the routes of catalog reach it through this wiring)
from app.shared.infrastructure.db.session import get_db


def get_video_category_repository(
    db: Session = Depends(get_db),
) -> VideoCategoryRepository:
    return SqlAlchemyVideoCategoryRepository(db)


def get_video_tag_repository(
    db: Session = Depends(get_db),
) -> VideoTagRepository:
    return SqlAlchemyVideoTagRepository(db)


def get_read_catalog(
    categories: VideoCategoryRepository = Depends(get_video_category_repository),
    tags: VideoTagRepository = Depends(get_video_tag_repository),
) -> ReadCatalog:
    return ReadCatalog(categories, tags)
