"""What other modules may ask of the catalog, without touching its tables (B-086)."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from app.modules.catalog.domain.catalog import VideoCategory, VideoTag
from app.modules.catalog.domain.ports import VideoCategoryRepository, VideoTagRepository


@dataclass(frozen=True)
class CatalogItems:
    """The categories and tags found, by id; one that no longer exists is not there."""

    categories: dict[UUID, VideoCategory] = field(default_factory=dict)
    tags: dict[UUID, VideoTag] = field(default_factory=dict)


class ReadCatalog:
    """The categories and tags of several clips, for the modules that show them.

    Why it exists:
        A clip only keeps the ids. Whoever shows a page of clips asks here once
        for all of them: one query for the categories and one for the tags,
        whatever the number of clips, and none when there is nothing to look up.
    """

    def __init__(self, categories: VideoCategoryRepository, tags: VideoTagRepository) -> None:
        self.categories = categories
        self.tags = tags

    def read(self, category_ids: Iterable[UUID], tag_ids: Iterable[UUID]) -> CatalogItems:
        wanted_categories, wanted_tags = set(category_ids), set(tag_ids)
        return CatalogItems(
            categories={c.id: c for c in self.categories.by_ids(wanted_categories)} if wanted_categories else {},
            tags={t.id: t for t in self.tags.by_ids(wanted_tags)} if wanted_tags else {},
        )
