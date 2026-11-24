from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.catalog.domain.ports import VideoCategoryRepository, VideoTagRepository
from app.modules.catalog.infrastructure.repository import (
    SqlAlchemyVideoCategoryRepository,
    SqlAlchemyVideoTagRepository,
)
from app.shared.infrastructure.db.session import get_db


def get_video_category_repository(
    db: Session = Depends(get_db),
) -> VideoCategoryRepository:
    return SqlAlchemyVideoCategoryRepository(db)


def get_video_tag_repository(
    db: Session = Depends(get_db),
) -> VideoTagRepository:
    return SqlAlchemyVideoTagRepository(db)
