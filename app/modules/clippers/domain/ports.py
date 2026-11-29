"""What clippers needs from storage and from other modules (videos, access, accounts, catalog)."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from app.modules.clippers.domain.profiles import ClipperProfile, ClipperUser, PublicClip


@dataclass(frozen=True)
class ClipperPage:
    items: list[ClipperProfile]
    total: int


class ClipperProfileRepository(ABC):
    @abstractmethod
    def get(self, user_id: UUID) -> ClipperProfile | None: ...

    @abstractmethod
    def save(self, profile: ClipperProfile) -> None:
        """Insert or replace the profile (no commit)."""

    @abstractmethod
    def remove(self, user_id: UUID) -> None: ...

    @abstractmethod
    def user_ids(self) -> set[UUID]:
        """Every stored profile, visible or not."""

    @abstractmethod
    def list_visible(self, query: str | None, limit: int, offset: int) -> ClipperPage:
        """Visible profiles, most clips first and then by username; ``query`` searches both stored names."""


class PublicClips(ABC):
    """The clips of videos that an anonymous visitor may see, as the ACL decides now."""

    @abstractmethod
    def of_owner(self, owner_id: UUID) -> list[PublicClip]:
        """The owner's ready clips an anonymous visitor may see."""

    @abstractmethod
    def all(self) -> list[PublicClip]:
        """Every ready clip an anonymous visitor may see."""

    @abstractmethod
    def owner_of(self, clip_id: UUID) -> UUID | None:
        """The owner of a clip that exists, public or not."""

    @abstractmethod
    def existing(self, clip_ids: Iterable[UUID]) -> set[UUID]:
        """Which of these clips still exist, public or not."""


@dataclass(frozen=True)
class StarClipView:
    id: UUID
    title: str
    thumbnail_url: str | None


class ClipCards(ABC):
    """Title and thumbnail of clips, only for those that are ready and public now."""

    @abstractmethod
    def public_cards(self, clip_ids: Iterable[UUID]) -> dict[UUID, StarClipView]: ...


class ClipperUsers(ABC):
    @abstractmethod
    def users(self, user_ids: Iterable[UUID]) -> dict[UUID, ClipperUser]:
        """Users that still exist; a missing id is a deleted user."""

    @abstractmethod
    def avatar(self, user_id: UUID) -> tuple[bytes, str] | None:
        """The avatar and its media type, or None."""


class CategoryNames(ABC):
    @abstractmethod
    def names(self, category_ids: Iterable[UUID]) -> dict[UUID, str]: ...
