"""The names a clip is shown with, which other modules keep (B-086)."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from app.modules.accounts.public import UserName, UserNames
from app.modules.catalog.public import CatalogItems, ReadCatalog, VideoCategory, VideoTag
from app.modules.videos.domain.video import Video


@dataclass(frozen=True)
class ClipLabels:
    """The owners, categories and tags of some clips, ready to show."""

    owners: dict[UUID, UserName] = field(default_factory=dict)
    catalog: CatalogItems = field(default_factory=CatalogItems)

    def owner(self, video: Video) -> UserName | None:
        return self.owners.get(video.owner_id)

    def categories(self, video: Video) -> list[VideoCategory]:
        """In the order of the clip; one deleted since the clip was read is left out."""
        return [self.catalog.categories[i] for i in video.category_ids if i in self.catalog.categories]

    def tags(self, video: Video) -> list[VideoTag]:
        return [self.catalog.tags[i] for i in video.tag_ids if i in self.catalog.tags]


class ReadClipLabels:
    """Reads the labels of all the clips of an answer at once, not one clip at a time (B-100)."""

    def __init__(self, users: UserNames, catalog: ReadCatalog) -> None:
        self.users = users
        self.catalog = catalog

    def read(self, videos: Iterable[Video]) -> ClipLabels:
        videos = list(videos)
        return ClipLabels(
            owners=self.users.read({video.owner_id for video in videos}),
            catalog=self.catalog.read(
                (category_id for video in videos for category_id in video.category_ids),
                (tag_id for video in videos for tag_id in video.tag_ids),
            )
        )
