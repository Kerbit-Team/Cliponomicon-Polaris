from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from uuid import UUID

from app.modules.catalog.domain.catalog import (
    VideoCategory,
    VideoCategoryCreate,
    VideoTag,
    VideoTagCreate,
)


class VideoCategoryRepository(ABC):
    @abstractmethod
    def list(self) -> list[VideoCategory]:
        pass

    @abstractmethod
    def search(self, *, name: str | None = None) -> list[VideoCategory]:
        pass

    @abstractmethod
    def get_by_id(self, category_id: UUID) -> VideoCategory | None:
        pass

    @abstractmethod
    def by_ids(self, category_ids: Iterable[UUID]) -> list[VideoCategory]:
        """Those that exist, in no particular order."""

    @abstractmethod
    def create(self, category: VideoCategoryCreate) -> VideoCategory:
        pass

    @abstractmethod
    def update(self, category_id: UUID, category: VideoCategoryCreate) -> VideoCategory | None:
        pass

    @abstractmethod
    def delete(self, category_id: UUID) -> bool:
        pass

    @abstractmethod
    def upsert_steam_category(self, category: VideoCategoryCreate) -> VideoCategory:
        pass


class VideoTagRepository(ABC):
    @abstractmethod
    def list(self) -> list[VideoTag]:
        pass

    @abstractmethod
    def get_by_id(self, tag_id: UUID) -> VideoTag | None:
        pass

    @abstractmethod
    def by_ids(self, tag_ids: Iterable[UUID]) -> list[VideoTag]:
        """Those that exist, in no particular order."""

    @abstractmethod
    def search(
        self,
        *,
        id: str | None = None,
        name: str | None = None,
    ) -> list[VideoTag]:
        pass

    @abstractmethod
    def create(self, tag: VideoTagCreate) -> VideoTag:
        pass

    @abstractmethod
    def update(self, tag_id: UUID, tag: VideoTagCreate) -> VideoTag | None:
        pass

    @abstractmethod
    def delete(self, tag_id: UUID) -> bool:
        pass
