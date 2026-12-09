from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from uuid import UUID
from uuid import uuid4

from app.modules.steam.domain.steam_game import SteamGame, SteamGameCreate
from app.modules.accounts.domain.user import OIDC_PASSWORD_HASH, AuthProvider, User, UserCreate, UserRole
from app.modules.access.public import ViewFilter
from app.modules.videos.application.access import clip_facts
from app.modules.videos.domain.ports import VideoListFilters, VideoListResult
from app.modules.videos.domain.video import Video, VideoCreate, VideoOwner
from app.modules.media.domain.media import (
    VideoProcessingError,
    VideoProcessingResult,
    VideoProcessingStatus,
)
from app.modules.catalog.domain.catalog import (
    VideoCategory,
    VideoCategoryCreate,
    VideoTag,
    VideoTagCreate,
)
from app.modules.interactions.domain.interaction import VideoReaction
from app.modules.interactions.domain.comments import CommentPage, VideoComment
from app.modules.interactions.domain.views import VideoView
from app.shared.infrastructure.providers.steam.steam_client import SteamApiError
from tests.factories import (
    make_steam_game,
    make_user,
    make_video,
    make_video_category,
    make_video_tag,
    make_video_variant,
    utc_now,
)


class FakeUserRepository:
    def __init__(self, users: list[User] | None = None) -> None:
        self.users: dict[UUID, User] = {}
        self.created: list[UserCreate] = []
        self.updated: list[tuple[UUID, dict]] = []
        self.deleted: list[UUID] = []

        for user in users or []:
            self.add(user)

    def add(self, user: User) -> User:
        self.users[user.id] = user
        return user

    def get_by_id(self, user_uuid: UUID, *, lock: bool = False) -> User | None:
        return self.users.get(user_uuid)

    def get_by_username(self, username: str) -> User | None:
        return next(
            (user for user in self.users.values() if user.username == username),
            None,
        )

    def get_by_oidc_subject(self, subject: str) -> User | None:
        return next(
            (user for user in self.users.values() if user.oidc_subject == subject),
            None,
        )

    def list_users(self) -> list[User]:
        return list(self.users.values())

    def has_user_with_role(self, role) -> bool:
        return any(user.role == role for user in self.users.values())

    def count_with_role(self, role) -> int:
        return sum(user.role == role for user in self.users.values())

    def move_oidc_identity(self, from_uuid: UUID, to_uuid: UUID) -> User | None:
        source, target = self.users.get(from_uuid), self.users.get(to_uuid)
        if source is None or target is None:
            return None
        identity = (source.oidc_subject, source.oidc_email, source.oidc_name, source.oidc_groups)
        source.oidc_subject = None
        target.oidc_subject, target.oidc_email, target.oidc_name, target.oidc_groups = identity
        target.auth_provider = AuthProvider.OIDC
        target.password_hash = OIDC_PASSWORD_HASH
        return target

    def create(self, user: UserCreate) -> User:
        self.created.append(user)
        created_user = make_user(
            username=user.username,
            display_name=user.display_name,
            bio=user.bio,
            avatar_image=user.avatar_image,
            password_hash=user.password_hash,
            ldap=user.ldap,
            auth_provider=user.auth_provider,
            oidc_subject=user.oidc_subject,
            oidc_email=user.oidc_email,
            oidc_name=user.oidc_name,
            oidc_groups=user.oidc_groups or [],
            role=user.role,
        )
        return self.add(created_user)

    def update(
        self,
        user_uuid: UUID,
        *,
        username: str | None = None,
        display_name: str | None = None,
        bio: str | None = None,
        avatar_image: bytes | None = None,
        password_hash: str | None = None,
        oidc_email: str | None = None,
        oidc_name: str | None = None,
        oidc_groups: list[str] | None = None,
        role: str | None = None,
        is_active: bool | None = None,
        last_login_at: datetime | None = None,
        clear_display_name: bool = False,
        clear_bio: bool = False,
        clear_avatar_image: bool = False,
    ) -> User | None:
        user = self.users.get(user_uuid)
        if user is None:
            return None

        changes = {
            "username": username,
            "display_name": display_name,
            "bio": bio,
            "avatar_image": avatar_image,
            "password_hash": password_hash,
            "oidc_email": oidc_email,
            "oidc_name": oidc_name,
            "oidc_groups": oidc_groups,
            "role": role,
            "is_active": is_active,
            "last_login_at": last_login_at,
            "clear_display_name": clear_display_name,
            "clear_bio": clear_bio,
            "clear_avatar_image": clear_avatar_image,
        }
        self.updated.append((user_uuid, changes))

        if username is not None:
            user.username = username
        if display_name is not None or clear_display_name:
            user.display_name = display_name
        if bio is not None or clear_bio:
            user.bio = bio
        if avatar_image is not None or clear_avatar_image:
            user.avatar_image = avatar_image
        if password_hash is not None:
            user.password_hash = password_hash
        if oidc_email is not None:
            user.oidc_email = oidc_email
        if oidc_name is not None:
            user.oidc_name = oidc_name
        if oidc_groups is not None:
            user.oidc_groups = oidc_groups
        if role is not None:
            user.role = UserRole(role)
        if is_active is not None:
            user.is_active = is_active
        if last_login_at is not None:
            user.last_login_at = last_login_at

        return user

    def delete(self, user_uuid: UUID) -> bool:
        self.deleted.append(user_uuid)
        return self.users.pop(user_uuid, None) is not None


class FakeSteamGameRepository:
    def __init__(self, games: list[SteamGame] | None = None) -> None:
        self.games: dict[int, SteamGame] = {}
        self.created: list[SteamGameCreate] = []
        self.upserted: list[tuple[int, str]] = []

        for game in games or []:
            self.add(game)

    def add(self, game: SteamGame) -> SteamGame:
        self.games[game.appid] = game
        return game

    def get_by_appid(self, appid: int) -> SteamGame | None:
        return self.games.get(appid)

    def create(self, steam_game: SteamGameCreate) -> SteamGame:
        self.created.append(steam_game)
        return self.add(make_steam_game(appid=steam_game.appid, name=steam_game.name))

    def upsert_by_appid(self, appid: int, name: str) -> SteamGame:
        self.upserted.append((appid, name))
        game = self.games.get(appid)
        if game is None:
            return self.create(SteamGameCreate(appid=appid, name=name))

        game.name = name
        return game


def _admitted(videos, access: ViewFilter | None) -> list[Video]:
    """The fake's version of the ACL's SQL filter: the same answer, from the domain."""
    return [video for video in videos if access is None or access.admits(clip_facts(video))]


class FakeVideoRepository:
    def __init__(self, videos: list[Video] | None = None) -> None:
        self.videos: dict[UUID, Video] = {}
        self.created: list[VideoCreate] = []
        self.updated: list[tuple[UUID, dict]] = []
        self.deleted: list[UUID] = []
        self.reset: list[UUID] = []
        self.processing_errors: dict[UUID, list[VideoProcessingError]] = {}
        self.favorites: set[tuple[UUID, UUID]] = set()
        self.reactions: dict[tuple[UUID, UUID, str], VideoReaction] = {}
        self.views: dict[tuple[UUID, UUID], VideoView] = {}  # (video_id, user_id), B-070
        self.comments: dict[UUID, VideoComment] = {}  # B-071
        self.tags: dict[UUID, VideoTag] = {}
        # Owners the real repository would load from the users table.
        self.owners: dict[UUID, VideoOwner] = {}

        for video in videos or []:
            self.add(video)

    def add(self, video: Video) -> Video:
        self.videos[video.id] = video
        for tag in video.tags:
            self.tags[tag.id] = tag
        return video

    def add_tag(self, tag: VideoTag) -> VideoTag:
        self.tags[tag.id] = tag
        return tag

    def get_by_id(self, video_id: UUID) -> Video | None:
        video = self.videos.get(video_id)
        return self._counted(video) if video is not None else None

    def _counted(self, video: Video) -> Video:
        """The video with its comments counted, as the real query does (B-071)."""
        count = sum(1 for c in self.comments.values() if c.video_id == video.id and not c.deleted)
        return replace(video, comment_count=count)

    def ready_clips(self, access, owner_id=None):
        from app.modules.videos.domain.ports import ReadyClip

        return [
            ReadyClip(video.id, video.owner_id, video.created_at, frozenset(c.id for c in video.categories))
            for video in _admitted(self.videos.values(), access)
            if video.processing_status == VideoProcessingStatus.READY and (owner_id is None or video.owner_id == owner_id)
        ]

    def existing_ids(self, video_ids):
        return {video_id for video_id in video_ids if video_id in self.videos}

    def list_visible(
        self,
        *,
        filters: VideoListFilters,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        videos = _admitted(self.videos.values(), filters.access)
        if filters.title:
            videos = [
                video
                for video in videos
                if filters.title.lower() in video.title.lower()
            ]
        if filters.owner_id is not None:
            videos = [video for video in videos if video.owner_id == filters.owner_id]
        if filters.created_from is not None:
            videos = [
                video
                for video in videos
                if video.created_at.date() >= filters.created_from
            ]
        if filters.created_to is not None:
            videos = [
                video
                for video in videos
                if video.created_at.date() <= filters.created_to
            ]
        if filters.edited is not None:
            videos = [video for video in videos if video.edited is filters.edited]
        if filters.processing_status is not None:
            videos = [video for video in videos if video.processing_status.value == filters.processing_status]
        if filters.category_ids:
            category_ids = set(filters.category_ids)
            videos = [
                video
                for video in videos
                if category_ids & {category.id for category in video.categories}
            ]
        if filters.tag_ids:
            tag_ids = set(filters.tag_ids)
            videos = [
                video
                for video in videos
                if tag_ids & {tag.id for tag in video.tags}
            ]
        if filters.seen is not None and filters.seen_by is not None:
            def is_seen(video) -> bool:
                view = self.views.get((video.id, filters.seen_by))
                return view is not None and view.seen

            videos = [video for video in videos if is_seen(video) is filters.seen]

        videos = self._sort_videos(videos, filters)

        return VideoListResult(items=[self._counted(video) for video in videos[offset : offset + limit]], total=len(videos))

    def create(self, video: VideoCreate) -> Video:
        self.created.append(video)
        created = self.add(
            make_video(
                id=video.id,
                owner_id=video.owner_id,
                owner_username="test-user",
                title=video.title,
                description=video.description,
                original_filename=video.original_filename,
                edited=video.edited,
                source_created_at=video.source_created_at,
                tags=self._tags_for_ids(video.tag_ids),
            )
        )
        owner = self.owners.get(video.owner_id)
        if owner is None:
            return created

        return self.add(replace(created, owner=owner))

    def update_metadata(
        self,
        video_id: UUID,
        *,
        title: str | None = None,
        description: str | None = None,
        edited: bool | None = None,
        category_ids: list[UUID] | None = None,
        tag_ids: list[UUID] | None = None,
        source_created_at: datetime | None = None,
        source_created_at_set: bool = False,
    ) -> Video | None:
        video = self.videos.get(video_id)
        if video is None:
            return None

        changes = {
            "title": title,
            "description": description,
            "edited": edited,
            "category_ids": category_ids,
            "tag_ids": tag_ids,
            "source_created_at": source_created_at,
            "source_created_at_set": source_created_at_set,
        }
        self.updated.append((video_id, changes))

        now = utc_now()
        updated_video = replace(
            video,
            title=title if title is not None else video.title,
            description=description if description is not None else video.description,
            edited=edited if edited is not None else video.edited,
            tags=self._tags_for_ids(tag_ids) if tag_ids is not None else video.tags,
            source_created_at=(
                source_created_at if source_created_at_set else video.source_created_at
            ),
            updated_at=now,
        )
        self.videos[video_id] = updated_video

        return updated_video

    def _tags_for_ids(self, tag_ids: list[UUID]) -> list[VideoTag]:
        tags = []
        for tag_id in dict.fromkeys(tag_ids):
            tag = self.tags.get(tag_id)
            if tag is None:
                tag = make_video_tag(id=tag_id, name=str(tag_id))
                self.tags[tag_id] = tag
            tags.append(tag)
        return tags

    def _sort_videos(
        self,
        videos: list[Video],
        filters: VideoListFilters,
    ) -> list[Video]:
        sortable_values = [
            (video, getattr(video, filters.sort_by, None))
            for video in videos
        ]
        non_null_values = [
            (video, value)
            for video, value in sortable_values
            if value is not None
        ]
        null_values = [video for video, value in sortable_values if value is None]
        non_null_values = sorted(non_null_values, key=lambda item: item[0].id)
        ordered_videos = [
            video
            for video, _value in sorted(
                non_null_values,
                key=lambda item: item[1],
                reverse=filters.sort_direction == "desc",
            )
        ]

        return ordered_videos + sorted(null_values, key=lambda video: video.id)

    def reassign_owner(self, from_owner_id: UUID, to_owner_id: UUID) -> int:
        mine = [video for video in self.videos.values() if video.owner_id == from_owner_id]
        for video in mine:
            self.videos[video.id] = replace(video, owner_id=to_owner_id)
        return len(mine)

    def delete(self, video_id: UUID) -> bool:
        self.deleted.append(video_id)
        return self.videos.pop(video_id, None) is not None


class FakeMediaProcessingRepository:
    """In-memory processing double that shares state with a FakeVideoRepository.

    Why it exists: the processing columns still live on the video row (B-086,
    step 0.5), so the fake reads and writes the videos kept by the video fake.
    """

    def __init__(self, video_repository: FakeVideoRepository) -> None:
        self.video_repository = video_repository

    def get_by_id(self, video_id: UUID) -> Video | None:
        return self.video_repository.get_by_id(video_id)

    def request_thumbnail(self, video_id: UUID, request_id: UUID) -> None:
        self._change(video_id, thumbnail_status="pending", thumbnail_error=None, thumbnail_request_id=request_id)

    def finish_thumbnail(self, video_id: UUID, request_id: UUID, thumbnail_path: str) -> int | None:
        video = self.video_repository.videos.get(video_id)
        if video is None or video.thumbnail_request_id != request_id:
            return None
        self._change(
            video_id, thumbnail_status="ready", thumbnail_error=None, thumbnail_path=thumbnail_path, thumbnail_request_id=None,
            thumbnail_version=video.thumbnail_version + 1,
        )
        return video.thumbnail_version + 1

    def fail_thumbnail(self, video_id: UUID, request_id: UUID, error: str) -> bool:
        video = self.video_repository.videos.get(video_id)
        if video is None or video.thumbnail_request_id != request_id:
            return False
        self._change(video_id, thumbnail_status="failed", thumbnail_error=error, thumbnail_request_id=None)
        return True

    def _change(self, video_id: UUID, **changes) -> None:
        video = self.video_repository.videos.get(video_id)
        if video is not None:
            self.video_repository.videos[video_id] = replace(video, **changes)

    @property
    def processing_errors(self):
        return self.video_repository.processing_errors

    @property
    def reset(self):
        return self.video_repository.reset

    @property
    def videos(self):
        return self.video_repository.videos

    def list_by_processing_status(
        self,
        statuses: list[str],
    ) -> list[Video]:
        status_values = set(statuses)
        return [
            video
            for video in self.videos.values()
            if video.processing_status.value in status_values
        ]

    def mark_processing(self, video_id: UUID) -> Video | None:
        video = self.videos.get(video_id)
        if video is None:
            return None

        updated_video = replace(
            video,
            processing_status=VideoProcessingStatus.PROCESSING,
        )
        self.videos[video_id] = updated_video
        return updated_video

    def mark_processed(
        self,
        video_id: UUID,
        result: VideoProcessingResult,
    ) -> Video | None:
        video = self.videos.get(video_id)
        if video is None:
            return None

        now = utc_now()
        variants = [
            make_video_variant(
                video_id=video_id,
                variant_type=variant.variant_type,
                codec=variant.codec,
                container=variant.container,
                width=variant.width,
                height=variant.height,
                bitrate_kbps=variant.bitrate_kbps,
                size_bytes=variant.size_bytes,
                path=variant.path,
            )
            for variant in result.variants
        ]
        updated_video = replace(
            video,
            processing_status=VideoProcessingStatus.READY,
            width=result.width,
            height=result.height,
            aspect_ratio=result.aspect_ratio,
            duration_seconds=result.duration_seconds,
            source_created_at=result.source_created_at or video.source_created_at,
            thumbnail_path=result.thumbnail_path,
            variants=variants,
            updated_at=now,
        )
        self.videos[video_id] = updated_video
        return updated_video

    def mark_failed(
        self,
        video_id: UUID,
        *,
        error_type: str,
        error_message: str,
        job_id: str | None,
        duration_ms: float | None,
        will_retry: bool = False,
    ) -> Video | None:
        video = self.videos.get(video_id)
        if video is None:
            return None

        errors = self.processing_errors.setdefault(video_id, [])
        processing_error = VideoProcessingError(
            id=uuid4(),
            video_id=video_id,
            attempt=len(errors) + 1,
            error_type=error_type,
            error_message=error_message,
            job_id=job_id,
            duration_ms=duration_ms,
            created_at=utc_now(),
        )
        errors.append(processing_error)
        updated_video = replace(
            video,
            processing_status=VideoProcessingStatus.PENDING if will_retry else VideoProcessingStatus.FAILED,
            latest_processing_error=processing_error,
        )
        self.videos[video_id] = updated_video
        return updated_video

    def reset_processing(self, video_id: UUID) -> Video | None:
        video = self.videos.get(video_id)
        if video is None:
            return None

        self.reset.append(video_id)
        updated_video = replace(
            video,
            processing_status=VideoProcessingStatus.PENDING,
            width=None,
            height=None,
            aspect_ratio=None,
            duration_seconds=None,
            source_created_at=None,
            thumbnail_path=None,
            variants=[],
        )
        self.videos[video_id] = updated_video
        return updated_video


class FakeInteractionRepository:
    """In-memory interactions double that shares state with a FakeVideoRepository.

    Why it exists: favorites update the favorite counter stored on the video, so
    the fake keeps favorites and reactions on the video fake, like the real tables
    live next to the videos table today (B-086, step 0.4).
    """

    def __init__(self, video_repository: FakeVideoRepository) -> None:
        self.video_repository = video_repository

    @property
    def videos(self) -> dict[UUID, Video]:
        return self.video_repository.videos

    @property
    def favorites(self) -> set[tuple[UUID, UUID]]:
        return self.video_repository.favorites

    @property
    def reactions(self) -> dict[tuple[UUID, UUID, str], VideoReaction]:
        return self.video_repository.reactions

    def add_favorite(self, video_id: UUID, user_id: UUID) -> None:
        key = (video_id, user_id)
        if key in self.favorites:
            return

        self.favorites.add(key)
        video = self.videos.get(video_id)
        if video is not None:
            self.videos[video_id] = replace(
                video,
                favorite_count=video.favorite_count + 1,
            )

    def remove_favorite(self, video_id: UUID, user_id: UUID) -> None:
        key = (video_id, user_id)
        if key not in self.favorites:
            return

        self.favorites.remove(key)
        video = self.videos.get(video_id)
        if video is not None:
            self.videos[video_id] = replace(
                video,
                favorite_count=max(video.favorite_count - 1, 0),
            )

    def list_favorites(
        self,
        *,
        user_id: UUID,
        access: ViewFilter | None,
        limit: int,
        offset: int,
    ) -> VideoListResult:
        videos = _admitted(
            [
                self.videos[video_id]
                for video_id, favorite_user_id in self.favorites
                if favorite_user_id == user_id and video_id in self.videos
            ],
            access,
        )
        videos = sorted(videos, key=lambda video: video.created_at, reverse=True)

        return VideoListResult(
            items=[self.video_repository._counted(video) for video in videos[offset : offset + limit]], total=len(videos)
        )

    def is_favorite(self, video_id: UUID, user_id: UUID) -> bool:
        return (video_id, user_id) in self.favorites

    def set_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> VideoReaction:
        now = utc_now()
        reaction = self.reactions.get((video_id, user_id, reaction_type))
        if reaction is None:
            reaction = VideoReaction(
                id=make_user().id,
                video_id=video_id,
                user_id=user_id,
                reaction_type=reaction_type,
                created_at=now,
                updated_at=now,
            )
        self.reactions[(video_id, user_id, reaction_type)] = reaction
        return reaction

    def remove_reaction(self, video_id: UUID, user_id: UUID) -> None:
        for key in list(self.reactions):
            reaction_video_id, reaction_user_id, _reaction_type = key
            if reaction_video_id == video_id and reaction_user_id == user_id:
                self.reactions.pop(key, None)

    def count_user_reactions(self, video_id: UUID, user_id: UUID) -> int:
        return sum(
            1
            for reaction_video_id, reaction_user_id, _reaction_type in self.reactions
            if reaction_video_id == video_id and reaction_user_id == user_id
        )

    def has_user_reaction(
        self,
        video_id: UUID,
        user_id: UUID,
        reaction_type: str,
    ) -> bool:
        return (video_id, user_id, reaction_type) in self.reactions

    def get_reaction_counts(self, video_id: UUID) -> dict[str, int]:
        counts: dict[str, int] = {}
        for (reaction_video_id, _user_id, _reaction_type), reaction in self.reactions.items():
            if reaction_video_id != video_id:
                continue
            counts[reaction.reaction_type] = counts.get(reaction.reaction_type, 0) + 1

        return counts


class FakeVideoCategoryRepository:
    def __init__(self, categories: list[VideoCategory] | None = None) -> None:
        self.categories: dict[UUID, VideoCategory] = {}
        self.created: list[VideoCategoryCreate] = []
        self.upserted: list[VideoCategoryCreate] = []

        for category in categories or []:
            self.add(category)

    def add(self, category: VideoCategory) -> VideoCategory:
        self.categories[category.id] = category
        return category

    def list(self) -> list[VideoCategory]:
        return sorted(self.categories.values(), key=lambda category: category.name)

    def search(self, *, name: str | None = None) -> list[VideoCategory]:
        name_filter = name.lower() if name is not None else None
        categories = self.categories.values()
        if name_filter is not None:
            categories = [
                category
                for category in categories
                if name_filter in category.name.lower()
            ]
        return sorted(categories, key=lambda category: category.name)

    def get_by_id(self, category_id: UUID) -> VideoCategory | None:
        return self.categories.get(category_id)

    def create(self, category: VideoCategoryCreate) -> VideoCategory:
        self.created.append(category)
        return self.add(
            make_video_category(
                name=category.name,
                source=category.source,
                steam_appid=category.steam_appid,
                steamgriddb_game_id=category.steamgriddb_game_id,
                thumbnail_vertical_url=category.thumbnail_vertical_url,
                thumbnail_horizontal_url=category.thumbnail_horizontal_url,
                thumbnail_vertical_image=category.thumbnail_vertical_image,
                thumbnail_vertical_content_type=category.thumbnail_vertical_content_type,
                thumbnail_horizontal_image=category.thumbnail_horizontal_image,
                thumbnail_horizontal_content_type=category.thumbnail_horizontal_content_type,
            )
        )

    def upsert_steam_category(self, category: VideoCategoryCreate) -> VideoCategory:
        self.upserted.append(category)
        existing = next(
            (
                stored_category
                for stored_category in self.categories.values()
                if (
                    category.steam_appid is not None
                    and stored_category.steam_appid == category.steam_appid
                )
                or (
                    category.steamgriddb_game_id is not None
                    and stored_category.steamgriddb_game_id == category.steamgriddb_game_id
                )
            ),
            None,
        )
        if existing is not None:
            updated = make_video_category(
                id=existing.id,
                name=category.name,
                source=category.source,
                steam_appid=category.steam_appid,
                steamgriddb_game_id=category.steamgriddb_game_id,
                thumbnail_vertical_url=category.thumbnail_vertical_url,
                thumbnail_horizontal_url=category.thumbnail_horizontal_url,
                thumbnail_vertical_image=category.thumbnail_vertical_image,
                thumbnail_vertical_content_type=category.thumbnail_vertical_content_type,
                thumbnail_horizontal_image=category.thumbnail_horizontal_image,
                thumbnail_horizontal_content_type=category.thumbnail_horizontal_content_type,
            )
            self.categories[existing.id] = updated
            return updated

        return self.create(category)

    def update(self, category_id: UUID, category: VideoCategoryCreate) -> VideoCategory | None:
        existing = self.categories.get(category_id)
        if existing is None:
            return None
        updated = make_video_category(
            id=category_id,
            name=category.name,
            source=existing.source,
            steam_appid=existing.steam_appid,
            steamgriddb_game_id=existing.steamgriddb_game_id,
            thumbnail_vertical_url=category.thumbnail_vertical_url,
            thumbnail_horizontal_url=category.thumbnail_horizontal_url,
            thumbnail_vertical_image=category.thumbnail_vertical_image,
            thumbnail_vertical_content_type=category.thumbnail_vertical_content_type,
            thumbnail_horizontal_image=category.thumbnail_horizontal_image,
            thumbnail_horizontal_content_type=category.thumbnail_horizontal_content_type,
        )
        self.categories[category_id] = updated
        return updated

    def delete(self, category_id: UUID) -> bool:
        return self.categories.pop(category_id, None) is not None


class FakeVideoTagRepository:
    def __init__(self, tags: list[VideoTag] | None = None) -> None:
        self.tags: dict[UUID, VideoTag] = {}
        self.created: list[VideoTagCreate] = []

        for tag in tags or []:
            self.add(tag)

    def add(self, tag: VideoTag) -> VideoTag:
        self.tags[tag.id] = tag
        return tag

    def list(self) -> list[VideoTag]:
        return sorted(self.tags.values(), key=lambda tag: tag.name)

    def get_by_id(self, tag_id: UUID) -> VideoTag | None:
        return self.tags.get(tag_id)

    def search(
        self,
        *,
        id: str | None = None,
        name: str | None = None,
    ) -> list[VideoTag]:
        id_filter = id.lower() if id is not None else None
        name_filter = name.lower() if name is not None else None
        tags = self.tags.values()
        if id_filter is not None:
            tags = [tag for tag in tags if id_filter in str(tag.id).lower()]
        if name_filter is not None:
            tags = [tag for tag in tags if name_filter in tag.name.lower()]
        return sorted(tags, key=lambda tag: tag.name)

    def create(self, tag: VideoTagCreate) -> VideoTag:
        self.created.append(tag)
        existing = next(
            (stored_tag for stored_tag in self.tags.values() if stored_tag.name == tag.name),
            None,
        )
        if existing is not None:
            return existing

        return self.add(make_video_tag(name=tag.name))

    def update(self, tag_id: UUID, tag: VideoTagCreate) -> VideoTag | None:
        existing = self.tags.get(tag_id)
        if existing is None:
            return None

        updated = make_video_tag(id=tag_id, name=tag.name)
        self.tags[tag_id] = updated
        return updated

    def delete(self, tag_id: UUID) -> bool:
        return self.tags.pop(tag_id, None) is not None


class FakeVideoStorage:
    def __init__(
        self,
        error: Exception | None = None,
        delete_error: Exception | None = None,
    ) -> None:
        self.error = error
        self.delete_error = delete_error
        self.saved: list[dict] = []
        self.deleted: list[UUID] = []
        self.deleted_all: list[UUID] = []
        self.deleted_processing_outputs: list[UUID] = []
        self.original_paths: dict[UUID, Path] = {}
        self.variant_paths: dict[tuple[UUID, str], Path] = {}
        self.thumbnail_paths: dict[UUID, Path] = {}

    def save_original(
        self,
        *,
        video_id: UUID,
        original_filename: str,
        content_type: str | None,
        file,
    ) -> None:
        if self.error is not None:
            raise self.error

        self.saved.append(
            {
                "video_id": video_id,
                "original_filename": original_filename,
                "content_type": content_type,
                "content": file.read(),
            }
        )

    def delete_original(self, video_id: UUID) -> None:
        self.deleted.append(video_id)

    def delete_video_files(self, video_id: UUID) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted_all.append(video_id)

    def delete_processing_outputs(self, video_id: UUID) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted_processing_outputs.append(video_id)

    def get_original_path(self, video_id: UUID) -> Path | None:
        return self.original_paths.get(video_id)

    def get_variant_path(self, video_id: UUID, variant_type) -> Path | None:
        return self.variant_paths.get((video_id, variant_type.value))

    def get_thumbnail_path(self, video_id: UUID) -> Path | None:
        return self.thumbnail_paths.get(video_id)


class FakeVideoTranscoder:
    def __init__(self, result: VideoProcessingResult | None = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.transcoded: list[UUID] = []
        self.extracted: list[tuple[UUID, float]] = []
        self.normalized: list[bytes] = []

    def extract_thumbnail(self, video_id: UUID, at_seconds: float, output: Path) -> None:
        self.extracted.append((video_id, at_seconds))
        if self.error is not None:
            raise self.error
        output.write_bytes(b"frame")

    def normalize_image(self, source: Path, output: Path) -> None:
        self.normalized.append(source.read_bytes())
        if self.error is not None:
            raise self.error
        output.write_bytes(b"normalized")

    def transcode(self, video_id: UUID) -> VideoProcessingResult:
        self.transcoded.append(video_id)
        if self.error is not None:
            raise self.error
        if self.result is not None:
            return self.result

        from app.modules.media.domain.media import (
            VideoAspectRatio,
            VideoVariantCreate,
            VideoVariantType,
        )

        return VideoProcessingResult(
            width=1920,
            height=1080,
            aspect_ratio=VideoAspectRatio.RATIO_16_9,
            duration_seconds=12.5,
            source_created_at=None,
            thumbnail_path=f"thumbnails/{video_id}/thumbnail.jpg",
            variants=[
                VideoVariantCreate(
                    variant_type=VideoVariantType.LOW_H264,
                    codec="h264",
                    container="mp4",
                    width=1280,
                    height=720,
                    bitrate_kbps=None,
                    size_bytes=1024,
                    path=f"variants/{video_id}/low_h264.mp4",
                ),
            ],
        )


class FakeOutbox:
    """Keeps what would reach the outbox; like the real one, it only counts once the caller commits."""

    def __init__(self) -> None:
        self.messages: list = []

    def add(self, message, *, message_id=None, correlation_id=None, causation_id=None) -> str:
        self.messages.append(message)
        return message_id or str(uuid4())


@dataclass
class FakeIdempotencyRecord:
    scope: str
    user_id: str
    key: str
    request_hash: str
    status: str
    response_status_code: int | None = None
    response_body: dict | None = None
    error_message: str | None = None


class FakeIdempotencyRepository:
    def __init__(self) -> None:
        self.records: dict[tuple[str, str, str], FakeIdempotencyRecord] = {}

    def get(
        self,
        *,
        scope: str,
        user_id: str,
        key: str,
    ) -> FakeIdempotencyRecord | None:
        return self.records.get((scope, user_id, key))

    def start(
        self,
        *,
        scope: str,
        user_id: str,
        key: str,
        request_hash: str,
    ) -> tuple[FakeIdempotencyRecord, bool]:
        existing_record = self.get(scope=scope, user_id=user_id, key=key)
        if existing_record is not None:
            return existing_record, False

        record = FakeIdempotencyRecord(
            scope=scope,
            user_id=user_id,
            key=key,
            request_hash=request_hash,
            status="processing",
        )
        self.records[(scope, user_id, key)] = record
        return record, True

    def complete(
        self,
        record: FakeIdempotencyRecord,
        *,
        response_status_code: int,
        response_body: dict,
    ) -> None:
        record.status = "completed"
        record.response_status_code = response_status_code
        record.response_body = response_body
        record.error_message = None

    def fail(self, record: FakeIdempotencyRecord, error_message: str) -> None:
        record.status = "failed"
        record.error_message = error_message

    def delete(self, record: FakeIdempotencyRecord) -> None:
        self.records.pop((record.scope, record.user_id, record.key), None)


class FakePasswordHasher:
    def __init__(self) -> None:
        self.hashed_passwords: list[str] = []
        self.verified_passwords: list[tuple[str, str]] = []

    def hash_password(self, plain_password: str) -> str:
        self.hashed_passwords.append(plain_password)
        return f"hashed:{plain_password}"

    def verify_password(self, plain_password: str, password_hash: str) -> bool:
        self.verified_passwords.append((plain_password, password_hash))
        return password_hash == f"hashed:{plain_password}"


class FakeAccessTokenService:
    def __init__(self, token: str = "fake-access-token") -> None:
        self.token = token
        self.users: list[User] = []
        self.session_ids: list = []

    def create_access_token(self, user: User, session_id=None) -> str:
        self.users.append(user)
        self.session_ids.append(session_id)
        return self.token


class FakeSessionRepository:
    """In-memory ``auth_sessions``: ``sessions`` by id, as the repository would store them."""

    def __init__(self, users=None) -> None:
        self.sessions: dict = {}
        self.users = {user.id: user for user in (users or [])}  # for search: username and role

    def add(self, session) -> None:
        self.sessions[session.id] = session

    def get(self, session_id, *, lock: bool = False):
        return self.sessions.get(session_id)

    def save(self, session) -> None:
        if session.id not in self.sessions:
            raise LookupError(session.id)
        self.sessions[session.id] = session

    def revoke_all(self, user_id, reason, now, *, keep=None) -> int:
        open_ones = [
            s for s in self.sessions.values() if s.user_id == user_id and s.revoked_at is None and s.id != keep
        ]
        for session in open_ones:
            self.sessions[session.id] = session.revoked(reason, now)
        return len(open_ones)

    def search(self, filters, *, limit: int, offset: int):
        """Filters by user, open or closed; ``users`` gives the username and role of each row."""
        from app.modules.accounts.domain.sessions import SessionPage, SessionRow

        rows = []
        for session in sorted(self.sessions.values(), key=lambda s: s.last_used_at, reverse=True):
            user = self.users.get(session.user_id)
            username, role = (user.username, user.role.value) if user else ("", "user")
            if filters.user_id is not None and session.user_id != filters.user_id:
                continue
            if filters.username and filters.username.lower() not in username.lower():
                continue
            if filters.lower_roles is not None and role not in filters.lower_roles and session.user_id != filters.own_user_id:
                continue
            if filters.open_at is not None and not session.is_live(filters.open_at):
                continue
            if filters.closed_at is not None and session.is_live(filters.closed_at):
                continue
            rows.append(SessionRow(session, username, role))
        return SessionPage(rows[offset : offset + limit], len(rows))

    def purge(self, closed_before) -> int:
        gone = [
            s.id
            for s in self.sessions.values()
            if (s.revoked_at and s.revoked_at < closed_before)
            or s.expires_at < closed_before
            or (s.exchange_until and s.exchange_until < closed_before)
        ]
        for session_id in gone:
            del self.sessions[session_id]
        return len(gone)

    def of(self, user_id) -> list:
        return [s for s in self.sessions.values() if s.user_id == user_id]


class FakeClock:
    def __init__(self, now: datetime | None = None) -> None:
        self.now = now or datetime(2026, 11, 28, 12, 0, 0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        from datetime import timedelta

        self.now += timedelta(**delta)


def fake_session_tokens(sessions: FakeSessionRepository | None = None, clock: FakeClock | None = None):
    from app.modules.accounts.application.sessions import SessionTokens
    from app.modules.accounts.domain.sessions import SessionPolicy

    return SessionTokens(sessions or FakeSessionRepository(), SessionPolicy, clock or FakeClock())


class FakeSteamClient:
    def __init__(
        self,
        *,
        profiles: dict[str, dict] | None = None,
        owned_games: dict[str, dict] | None = None,
        errors: dict[str, Exception] | None = None,
    ) -> None:
        self.profiles = profiles or {}
        self.owned_games = owned_games or {}
        self.errors = errors or {}
        self.player_summary_requests: list[str] = []
        self.owned_games_requests: list[tuple[str, bool, str]] = []

    def get_player_summary(self, steam_id_or_vanity: str) -> dict:
        self.player_summary_requests.append(steam_id_or_vanity)
        error = self.errors.get(steam_id_or_vanity)
        if error is not None:
            raise error

        profile = self.profiles.get(steam_id_or_vanity)
        if profile is None:
            raise SteamApiError("Steam user not found", status_code=404)

        return profile

    def get_owned_games(
        self,
        steam_id_or_vanity: str,
        include_played_free_games: bool = True,
        language: str = "english",
    ) -> dict:
        self.owned_games_requests.append(
            (steam_id_or_vanity, include_played_free_games, language)
        )
        error = self.errors.get(steam_id_or_vanity)
        if error is not None:
            raise error

        return self.owned_games.get(
            steam_id_or_vanity,
            {"steamid": steam_id_or_vanity, "game_count": 0, "games": []},
        )


class FakeSteamGridDbClient:
    def __init__(
        self,
        *,
        games_by_search: dict[str, list[dict]] | None = None,
        games_by_appid: dict[int, dict] | None = None,
        games_by_id: dict[int, dict] | None = None,
        grids_by_game_dimensions: dict[tuple[int, str], list[dict]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.games_by_search = games_by_search or {}
        self.games_by_appid = games_by_appid or {}
        self.games_by_id = games_by_id or {}
        self.grids_by_game_dimensions = grids_by_game_dimensions or {}
        self.error = error
        self.search_requests: list[str] = []
        self.appid_requests: list[int] = []
        self.game_id_requests: list[int] = []
        self.grid_requests: list[tuple[int, str, int]] = []

    def search_games(self, term: str) -> list[dict]:
        if self.error is not None:
            raise self.error
        self.search_requests.append(term)
        return self.games_by_search.get(term, [])

    def get_game_by_steam_appid(self, appid: int) -> dict:
        if self.error is not None:
            raise self.error
        self.appid_requests.append(appid)
        return self.games_by_appid.get(appid, {})

    def get_game_by_id(self, game_id: int) -> dict:
        if self.error is not None:
            raise self.error
        self.game_id_requests.append(game_id)
        return self.games_by_id.get(game_id, {})

    def get_grids(
        self,
        game_id: int,
        *,
        dimensions: str,
        limit: int = 1,
        page: int | None = None,
    ) -> list[dict]:
        if self.error is not None:
            raise self.error
        self.grid_requests.append((game_id, dimensions, limit, page))
        return self.grids_by_game_dimensions.get((game_id, dimensions), [])


class FakeUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.tracked: list = []
        self.saved_events: list = []  # what would have reached the outbox

    def track(self, *entities) -> None:
        self.tracked.extend(entities)

    def commit(self) -> None:
        self.commits += 1
        for entity in self.tracked:
            self.saved_events.extend(entity.pull_events())
        self.tracked.clear()

    def rollback(self) -> None:
        self.rollbacks += 1
        self.tracked.clear()


class FakeAuditLog:
    def __init__(self) -> None:
        self.entries: list = []

    def record(self, entry) -> None:
        self.entries.append(entry)


class FakeWorkerEventLog:
    def __init__(self, events=None) -> None:
        self.events = list(events or [])
        self.recorded: list = []

    def record(self, event) -> None:
        self.recorded.append(event)

    def list(self, filters, *, limit: int, offset: int):
        from app.modules.media.domain.operations import WorkerEventPage

        def matches(event) -> bool:
            if filters.level and event.level != filters.level:
                return False
            if filters.event_type and event.event_type != filters.event_type:
                return False
            if filters.video_id and event.video_id != filters.video_id:
                return False
            if filters.search:
                needle = filters.search.lower()
                return needle in event.message.lower() or needle in event.event_type.lower()
            return True

        found = sorted((event for event in self.events if matches(event)), key=lambda event: event.created_at, reverse=True)
        return WorkerEventPage(items=found[offset : offset + limit], total=len(found))

    def get(self, event_id: str):
        return next((event for event in self.events if event.id == event_id), None)


class FakeAuditTrail:
    def __init__(self, records=None) -> None:
        self.records = list(records or [])

    def list(self, filters, *, limit: int, offset: int):
        from app.shared.domain.audit import AuditPage

        def matches(record) -> bool:
            if filters.action and record.action != filters.action:
                return False
            if filters.entity_type and record.entity_type != filters.entity_type:
                return False
            if filters.result and record.result != filters.result:
                return False
            if filters.search:
                needle = filters.search.lower()
                return needle in record.actor_name.lower() or needle in record.entity_id.lower()
            return True

        found = sorted((r for r in self.records if matches(r)), key=lambda r: r.created_at, reverse=True)
        return AuditPage(items=found[offset : offset + limit], total=len(found))

    def get(self, entry_id: str):
        return next((record for record in self.records if record.id == entry_id), None)


class FakeLockHandle:
    def __init__(self, lock: "FakeDistributedLock", name: str) -> None:
        self.lock = lock
        self.name = name

    def is_held(self) -> bool:
        return self.lock.holders.get(self.name) is self

    def release(self) -> None:
        if self.is_held():
            del self.lock.holders[self.name]

    def lose(self) -> None:
        """Like the database closing the holder's connection."""
        self.release()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.release()


class FakeDistributedLock:
    """Every instance built with the same ``holders`` dict acts like one database."""

    def __init__(self, holders: dict | None = None) -> None:
        self.holders = holders if holders is not None else {}

    def acquire(self, name: str, *, wait_seconds: float = 0):
        if name in self.holders:
            return None
        handle = FakeLockHandle(self, name)
        self.holders[name] = handle
        return handle


def subject_matches(subject_filter: str, subject: str) -> bool:
    """NATS wildcards: ``*`` is one token, ``>`` the rest."""
    wanted, got = subject_filter.split("."), subject.split(".")
    for index, token in enumerate(wanted):
        if token == ">":
            return len(got) > index
        if index >= len(got) or (token != "*" and token != got[index]):
            return False
    return len(got) == len(wanted)


class FakeBusState:
    """What a NATS server keeps; every FakeEventBus built on the same state talks to the same server."""

    def __init__(self) -> None:
        self.streams_ready = False
        self.log: list[tuple[int, str, str, object]] = []  # (sequence, stream, subject, envelope)
        self.ids: set[str] = set()
        self.cursors: dict[str, int] = {}
        self.pending: dict[str, set[int]] = {}
        self.redeliver: dict[str, list[int]] = {}
        self.done_jobs: set[int] = set()
        self.listeners: dict[str, list] = {}
        self.heartbeats: list[int] = []
        self.ack_waits: dict[str, float | None] = {}
        self.max_ack_pending: dict[str, int | None] = {}
        self.filters: dict[str, str] = {}
        self.purged: set[int] = set()


class FakeBusMessage:
    def __init__(self, state: FakeBusState, consumer: str, sequence: int, stream: str, envelope) -> None:
        self.state, self.consumer, self.sequence, self.stream, self.envelope = state, consumer, sequence, stream, envelope

    def ack(self) -> None:
        self.state.pending[self.consumer].discard(self.sequence)
        if self.stream == "JOBS":
            self.state.done_jobs.add(self.sequence)

    def retry(self, delay_seconds: float = 0) -> None:
        self.state.pending[self.consumer].discard(self.sequence)
        self.state.redeliver[self.consumer].append(self.sequence)

    def in_progress(self) -> None:
        self.state.heartbeats.append(self.sequence)


class FakeEventBus:
    def __init__(self, state: FakeBusState | None = None) -> None:
        self.state = state if state is not None else FakeBusState()
        self.waiting: set[str] = set()
        self.woken: set[str] = set()
        self.signals_sent: list[str] = []

    @staticmethod
    def _stream(subject: str) -> str | None:
        if subject.startswith("cliponomicon.events."):
            return "EVENTS"
        if subject.startswith("cliponomicon.jobs."):
            return "JOBS"
        return None

    def ensure_streams(self, limits) -> None:
        self.state.streams_ready = True
        self.limits = limits

    def publish(self, subject: str, envelope) -> None:
        from app.shared.domain.messaging import PublishError

        stream = self._stream(subject)
        if not self.state.streams_ready or stream is None:
            raise PublishError(f"No stream takes the subject {subject}")
        if envelope.id in self.state.ids:
            return
        self.state.ids.add(envelope.id)
        self.state.log.append((len(self.state.log) + 1, stream, subject, envelope))

    @property
    def published(self) -> list:
        return [(subject, envelope) for _, _, subject, envelope in self.state.log]

    def backlog(self, stream: str, consumer: str):
        from app.shared.domain.messaging import Backlog

        state = self.state
        subject_filter = state.filters.get(consumer)
        if subject_filter is None:
            return None
        pending = state.pending.get(consumer, set())
        cursor = state.cursors.get(consumer, 0)
        waiting = len(state.redeliver.get(consumer, [])) + sum(
            1
            for sequence, in_stream, subject, _ in state.log
            if in_stream == stream
            and sequence > cursor
            and subject_matches(subject_filter, subject)
            and sequence not in state.done_jobs
            and sequence not in state.purged
        )
        return Backlog(waiting=waiting, in_flight=len(pending))

    def stored_messages(self, stream: str) -> int:
        return sum(
            1
            for sequence, in_stream, _subject, _envelope in self.state.log
            if in_stream == stream
            and sequence not in self.state.purged
            and not (stream == "JOBS" and sequence in self.state.done_jobs)
        )

    def purge(self, stream: str) -> None:
        state = self.state
        dropped = {sequence for sequence, in_stream, _subject, _envelope in state.log if in_stream == stream}
        state.purged |= dropped
        for pending in state.pending.values():
            pending -= dropped
        for consumer, waiting in state.redeliver.items():
            state.redeliver[consumer] = [sequence for sequence in waiting if sequence not in dropped]

    def fetch(
        self,
        consumer: str,
        subject_filter: str,
        *,
        max_messages: int = 10,
        timeout_seconds: float = 1,
        ack_wait_seconds: float | None = None,
        max_ack_pending: int | None = None,
    ) -> list:
        state = self.state
        state.ack_waits[consumer] = ack_wait_seconds
        state.max_ack_pending[consumer] = max_ack_pending
        state.filters[consumer] = subject_filter
        stream = self._stream(subject_filter)
        pending = state.pending.setdefault(consumer, set())
        redeliver = state.redeliver.setdefault(consumer, [])
        cursor = state.cursors.get(consumer, 0)
        by_sequence = {sequence: (s, subject, envelope) for sequence, s, subject, envelope in state.log}
        chosen = [sequence for sequence in redeliver[:max_messages]]
        del redeliver[: len(chosen)]
        for sequence, s, subject, _ in state.log:
            if len(chosen) >= max_messages:
                break
            if sequence <= cursor or s != stream or not subject_matches(subject_filter, subject):
                continue
            if sequence in state.purged:
                continue
            if stream == "JOBS" and (sequence in state.done_jobs or any(sequence in p for p in state.pending.values())):
                continue
            chosen.append(sequence)
            cursor = sequence
        state.cursors[consumer] = cursor
        pending.update(chosen)
        return [
            FakeBusMessage(state, consumer, sequence, by_sequence[sequence][0], by_sequence[sequence][2])
            for sequence in chosen
        ]

    def signal(self, name: str) -> None:
        self.signals_sent.append(name)
        for bus in self.state.listeners.get(name, []):
            bus.woken.add(name)

    def wait_for_signal(self, name: str, timeout_seconds: float) -> bool:
        if name not in self.waiting:
            self.waiting.add(name)
            self.state.listeners.setdefault(name, []).append(self)
        if name in self.woken:
            self.woken.discard(name)
            return True
        return False

    def close(self) -> None:
        pass


class FakeWorkerPool:
    """The supervisor's crew in memory: ``die()`` plays a child that crashed."""

    def __init__(self) -> None:
        self.alive = 0
        self.dead = 0
        self.working = 0
        self.log: list[tuple[str, float]] = []

    def size(self) -> int:
        return self.alive

    def busy(self) -> int:
        return min(self.working, self.alive)

    def grow(self, count: int = 1) -> None:
        self.alive += count
        self.log.append(("grow", count))

    def shrink(self, count: int = 1) -> None:
        self.alive -= count
        self.log.append(("shrink", count))

    def die(self, count: int = 1) -> None:
        self.alive -= count
        self.dead += count

    def reap(self) -> int:
        died, self.dead = self.dead, 0
        return died

    def stop(self, grace_seconds: float) -> None:
        self.log.append(("stop", grace_seconds))
        self.alive = 0


def stub_session(user_id, *, remember: bool = False):
    """An open session for stubs that return a ``LoginResult`` without opening one."""
    from datetime import timedelta

    from app.modules.accounts.domain.sessions import AuthSession

    now = datetime(2026, 11, 28, 12, 0, 0)
    return AuthSession(
        id=uuid4(), user_id=user_id, user_agent=None, remember=remember, token_hash="x" * 64,
        created_at=now, last_used_at=now, expires_at=now + timedelta(hours=12),
        absolute_expires_at=now + timedelta(days=90),
    )


class FakeAccessRuleRepository:
    """In-memory ``AccessRuleRepository`` (access, B-068)."""

    def __init__(self, rules=()) -> None:
        from uuid import uuid4

        self._uuid4 = uuid4
        self.rules: dict = {}
        for rule in rules:
            self.add(rule)

    def add(self, rule):
        from dataclasses import replace

        stored = replace(rule, id=rule.id or self._uuid4())
        self.rules[stored.id] = stored
        return stored

    def find(self, subject, action, scope):
        return next(
            (r for r in self.rules.values() if (r.subject, r.action, r.scope) == (subject, action, scope)), None
        )

    def get(self, rule_id):
        return self.rules.get(rule_id)

    def remove(self, rule_id) -> None:
        self.rules.pop(rule_id, None)

    def of_subject(self, subject):
        return [r for r in self.rules.values() if r.subject == subject]

    def of_scope(self, scope):
        return [r for r in self.rules.values() if r.scope == scope]

    def all(self):
        return list(self.rules.values())

    def touching(self, clip, subjects):
        from app.modules.access.public import INSTANCE, Scope

        scopes = {INSTANCE, Scope.clip(clip.id)}
        scopes |= {Scope.category(c) for c in clip.category_ids} | {Scope.tag(t) for t in clip.tag_ids}
        return [r for r in self.rules.values() if r.subject in subjects and r.scope in scopes]

    def for_listing(self, subjects):
        from app.modules.access.public import Action

        return [r for r in self.rules.values() if r.subject in subjects and r.action == Action.VIEW]

    def remove_of_clip(self, clip_id) -> int:
        from app.modules.access.public import Scope

        doomed = [r.id for r in self.rules.values() if r.scope == Scope.clip(clip_id)]
        for rule_id in doomed:
            del self.rules[rule_id]
        return len(doomed)


def open_access(*rules):
    """A ``CheckAccess`` over these rules, for tests that build the use cases by hand."""
    from app.modules.access.public import CheckAccess

    return CheckAccess(FakeAccessRuleRepository(rules))


class FakeUserDirectory:
    """``UserDirectory`` for tests: ``known=None`` knows every user."""

    def __init__(self, known=None) -> None:
        self.known = None if known is None else set(known)

    def exists(self, user_id) -> bool:
        return self.known is None or user_id in self.known


def rules_manager(repository=None, unit_of_work=None, audit=None, users=None):
    """A ``ManageRules`` over fakes; pass the upload's unit of work to share its commit."""
    from app.modules.access.public import ManageRules

    return ManageRules(
        repository if repository is not None else FakeAccessRuleRepository(),
        unit_of_work if unit_of_work is not None else FakeUnitOfWork(),
        audit if audit is not None else FakeAuditLog(),
        utc_now,
        users if users is not None else FakeUserDirectory(),
    )


class FakeRuleTargets:
    """``RuleTargets`` over plain dicts and a ``FakeVideoRepository`` (access, B-068 phase C)."""

    def __init__(self, videos=None, users=None, categories=None, tags=None) -> None:
        self.videos = videos if videos is not None else FakeVideoRepository()
        self.users = dict(users or {})  # id -> username
        self.categories = dict(categories or {})  # id -> name
        self.tags = dict(tags or {})

    def user_id(self, username):
        return next((uid for uid, name in self.users.items() if name == username), None)

    def username(self, user_id):
        return self.users.get(user_id)

    def scope_id(self, scope_type, name):
        from app.modules.access.public import ScopeType

        names = self.categories if scope_type == ScopeType.CATEGORY else self.tags
        return next((key for key, value in names.items() if value.lower() == name.strip().lower()), None)

    def scope_name(self, scope):
        from app.modules.access.public import ScopeType

        if scope.type == ScopeType.CLIP:
            video = self.videos.get_by_id(scope.id)
            return video.title if video is not None else None
        return (self.categories if scope.type == ScopeType.CATEGORY else self.tags).get(scope.id)

    def clip(self, clip_id):
        video = self.videos.get_by_id(clip_id)
        return clip_facts(video) if video is not None else None


def rules_console(repository=None, targets=None, audit=None):
    """A ``RulesConsole`` over fakes, sharing ``repository`` with whatever else reads the rules."""
    from app.modules.access.public import RulesConsole

    repository = repository if repository is not None else FakeAccessRuleRepository()
    return RulesConsole(repository, rules_manager(repository, audit=audit), targets or FakeRuleTargets())


class FakeDecisionCache:
    """``AccessDecisionCache`` in memory, with the same generations as the Redis one; ``broken`` makes it fail."""

    def __init__(self) -> None:
        self.gen, self.answers, self.broken, self.flushes = 0, {}, False, 0

    def _check(self) -> None:
        if self.broken:
            from app.modules.access.domain.ports import DecisionCacheUnavailable

            raise DecisionCacheUnavailable("redis is down")

    def generation(self):
        self._check()
        return str(self.gen)

    def view_filter(self, generation, actor_key):
        self._check()
        return self.answers.get(("filter", generation, actor_key))

    def store_view_filter(self, generation, actor_key, access):
        self._check()
        self.answers[("filter", generation, actor_key)] = access

    def decision(self, generation, key):
        self._check()
        return self.answers.get(("can", generation, key))

    def store_decision(self, generation, key, allowed):
        self._check()
        self.answers[("can", generation, key)] = allowed

    def forget_all(self):
        self._check()
        self.gen += 1
        self.flushes += 1


class CountingAccessRuleRepository(FakeAccessRuleRepository):
    """Counts the reads a decision needs, to tell a cached answer from a computed one."""

    def __init__(self, rules=()) -> None:
        super().__init__(rules)
        self.reads = 0

    def touching(self, clip, subjects):
        self.reads += 1
        return super().touching(clip, subjects)

    def for_listing(self, subjects):
        self.reads += 1
        return super().for_listing(subjects)


class FakeTemporaryLinkRepository:
    """In-memory ``TemporaryLinkRepository`` (access, B-069)."""

    def __init__(self, links=()) -> None:
        self.links: dict = {}
        for link in links:
            self.add(link)

    def add(self, link):
        from dataclasses import replace
        from uuid import uuid4

        stored = replace(link, id=link.id or uuid4(), code=None)
        self.links[stored.id] = stored
        return stored

    def get(self, link_id):
        return self.links.get(link_id)

    def save(self, link) -> None:
        self.links[link.id] = link

    def _newest_first(self, links):
        return sorted(links, key=lambda link: link.created_at, reverse=True)

    def of_clip(self, clip_id):
        return self._newest_first(link for link in self.links.values() if link.clip_id == clip_id)

    def of_creator(self, user_id, limit, offset):
        mine = self._newest_first(link for link in self.links.values() if link.created_by == user_id)
        return mine[offset : offset + limit], len(mine)

    def all(self):
        return self._newest_first(self.links.values())

    def purge(self, before) -> int:
        gone = [
            link_id
            for link_id, link in self.links.items()
            if (link.revoked_at is not None and link.revoked_at < before) or link.expires_at < before
        ]
        for link_id in gone:
            del self.links[link_id]
        return len(gone)

    def by_code_hash(self, code_hash):
        return next((link for link in self.links.values() if link.code_hash == code_hash), None)

    def record_use(self, link_id, at) -> None:
        from dataclasses import replace

        link = self.links[link_id]
        self.links[link_id] = replace(link, uses=link.uses + 1, last_used_at=at)

    def remove_of_clip(self, clip_id) -> int:
        gone = [link_id for link_id, link in self.links.items() if link.clip_id == clip_id]
        for link_id in gone:
            del self.links[link_id]
        return len(gone)

    def reassign_creator(self, from_user_id, to_user_id) -> int:
        from dataclasses import replace

        mine = [link for link in self.links.values() if link.created_by == from_user_id]
        for link in mine:
            self.links[link.id] = replace(link, created_by=to_user_id)
        return len(mine)


class FakeViewRepository:
    """In-memory seen and not seen (B-070), on the video fake so ``?seen=`` and the ACL see the same clips."""

    def __init__(self, video_repository: FakeVideoRepository) -> None:
        self.video_repository = video_repository

    @property
    def views(self):
        return self.video_repository.views

    def record_view(self, video_id, user_id, at, origin, device) -> None:
        old = self.views.get((video_id, user_id))
        if old is None:
            self.views[(video_id, user_id)] = VideoView(video_id, user_id, True, at, at, at, 1, origin, device)
            return
        self.views[(video_id, user_id)] = replace(
            old,
            seen=True,
            seen_at=old.seen_at if old.seen else at,
            first_seen_at=old.first_seen_at or at,
            last_seen_at=at,
            view_count=old.view_count + 1,
            last_origin=origin,
            last_device=device,
        )

    def mark_seen(self, video_ids, user_id, at) -> None:
        for video_id in video_ids:
            old = self.views.get((video_id, user_id))
            if old is None:
                self.views[(video_id, user_id)] = VideoView(video_id, user_id, True, at, None, None, 0, None, None)
            elif not old.seen:
                self.views[(video_id, user_id)] = replace(old, seen=True, seen_at=at)

    def unmark(self, video_id, user_id) -> None:
        old = self.views.get((video_id, user_id))
        if old is not None:
            self.views[(video_id, user_id)] = replace(old, seen=False)

    def get(self, video_id, user_id):
        return self.views.get((video_id, user_id))

    def seen_at_by_video(self, user_id, video_ids):
        return {
            video_id: view.seen_at
            for video_id in video_ids
            if (view := self.views.get((video_id, user_id))) is not None and view.seen
        }

    def visible_clip_ids(self, access, video_ids):
        videos = self.video_repository.videos.values()
        if video_ids is not None:
            wanted = set(video_ids)
            videos = [video for video in videos if video.id in wanted]
        return [video.id for video in _admitted(videos, access)]


class FakeCommentRepository:
    """In-memory comments (B-071), on the video fake so ``comment_count`` counts the same ones."""

    def __init__(self, video_repository: FakeVideoRepository) -> None:
        self.video_repository = video_repository

    @property
    def comments(self) -> dict[UUID, VideoComment]:
        return self.video_repository.comments

    def add(self, comment: VideoComment) -> VideoComment:
        self.comments[comment.id] = comment
        return comment

    def get(self, comment_id: UUID) -> VideoComment | None:
        return self.comments.get(comment_id)

    def save(self, comment: VideoComment) -> None:
        if comment.id in self.comments:
            self.comments[comment.id] = comment

    def of_clip(self, video_id: UUID, limit: int, offset: int) -> CommentPage:
        items = sorted((c for c in self.comments.values() if c.video_id == video_id), key=lambda c: c.created_at)
        return CommentPage(items[offset : offset + limit], len(items))

    def counts(self, video_ids: list[UUID]) -> dict[UUID, int]:
        counts: dict[UUID, int] = {}
        for comment in self.comments.values():
            if comment.video_id in video_ids and not comment.deleted:
                counts[comment.video_id] = counts.get(comment.video_id, 0) + 1
        return counts

    def all_with_titles(self) -> list[tuple[VideoComment, str]]:
        videos = self.video_repository.videos
        items = sorted(self.comments.values(), key=lambda c: c.created_at, reverse=True)
        return [(c, videos[c.video_id].title) for c in items if c.video_id in videos]


class FakeAuthorNames:
    """Usernames from a FakeUserRepository, or from a plain dict."""

    def __init__(self, names: dict[UUID, str] | None = None) -> None:
        self.names = names or {}

    def usernames(self, user_ids: list[UUID]) -> dict[UUID, str]:
        return {user_id: self.names[user_id] for user_id in user_ids if user_id in self.names}


class FakeClipperProfileRepository:
    """In-memory ``ClipperProfileRepository`` (clippers, B-073), with the same order and search as the SQL one."""

    def __init__(self) -> None:
        self.profiles: dict = {}

    def get(self, user_id):
        from dataclasses import replace

        profile = self.profiles.get(user_id)
        return replace(profile) if profile is not None else None

    def save(self, profile) -> None:
        from dataclasses import replace

        self.profiles[profile.user_id] = replace(profile)

    def remove(self, user_id) -> None:
        self.profiles.pop(user_id, None)

    def user_ids(self):
        return set(self.profiles)

    def list_visible(self, query, limit, offset):
        from app.modules.clippers.domain.ports import ClipperPage

        found = [
            profile
            for profile in self.profiles.values()
            if profile.visible
            and (
                query is None
                or query.lower() in profile.username.lower()
                or query.lower() in (profile.display_name or "").lower()
            )
        ]
        found.sort(key=lambda profile: (-profile.clip_count, profile.username, str(profile.user_id)))
        return ClipperPage(found[offset : offset + limit], len(found))


class FakeClipperUsers:
    """``ClipperUsers`` over a dict of id → (username, display_name, avatar bytes or None)."""

    def __init__(self, users=None) -> None:
        self.users_by_id = dict(users or {})

    def users(self, user_ids):
        from app.modules.clippers.domain.profiles import ClipperUser

        return {
            user_id: ClipperUser(user_id, *self.users_by_id[user_id][:2], self.users_by_id[user_id][2] is not None)
            for user_id in user_ids
            if user_id in self.users_by_id
        }

    def avatar(self, user_id):
        image = self.users_by_id.get(user_id, (None, None, None))[2]
        return (image, "image/png") if image else None


class FakeCategoryNames:
    def __init__(self, names=None) -> None:
        self.by_id = dict(names or {})

    def names(self, category_ids):
        return {category_id: self.by_id[category_id] for category_id in category_ids if category_id in self.by_id}


class FakeCarouselStore:
    """In-memory ``CarouselStore`` (discovery, B-078); ``down`` makes it fail like a missing Redis."""

    def __init__(self) -> None:
        self.days: dict = {}
        self.down = False

    def _check(self) -> None:
        from app.modules.discovery.domain.ports import CarouselStoreUnavailable

        if self.down:
            raise CarouselStoreUnavailable("redis is down")

    def get(self, day):
        self._check()
        return list(self.days[day]) if day in self.days else None

    def keep(self, day, clip_ids):
        self._check()
        self.days.setdefault(day, list(clip_ids))
        return list(self.days[day])


class FakeDeliveryRepository:
    """``DeliveryRepository`` of notifications (B-046), keyed by kind and subject."""

    def __init__(self) -> None:
        self.rows: dict[tuple, object] = {}

    def find(self, kind, subject):
        return self.rows.get((kind, subject))

    def record(self, delivery) -> None:
        self.rows[(delivery.kind, delivery.subject)] = delivery


class FakeDiscordChannel:
    """A Discord webhook that keeps what it is sent; ``error`` makes every post fail."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.posts: list[tuple[str, str]] = []

    def post(self, webhook_url: str, content: str) -> None:
        if self.error is not None:
            raise self.error
        self.posts.append((webhook_url, content))


class FakeCatalogReferences:
    """``CatalogReferences`` of videos (B-004): every id exists except those in ``missing``."""

    def __init__(self) -> None:
        self.missing: set = set()

    def unknown(self, category_ids, tag_ids):
        pick = lambda ids: [i for i in dict.fromkeys(ids) if i in self.missing]  # noqa: E731
        return pick(category_ids), pick(tag_ids)


class FakeInteractionMergeStore:
    """In-memory ``InteractionMergeStore`` (B-082): rows by (user, clip), and each clip's favourite count."""

    def __init__(self) -> None:
        self.favorite_rows: dict = {}  # (user_id, video_id) -> created_at
        self.reaction_rows: dict = {}  # (user_id, video_id) -> list[ReactionRow]
        self.view_rows: dict = {}  # (user_id, video_id) -> VideoView
        self.favorite_counts: dict = {}  # video_id -> int
        self.comment_authors: dict = {}  # comment_id -> [author_id, deleted_by]

    def favorites(self, user_id):
        return {video: at for (user, video), at in self.favorite_rows.items() if user == user_id}

    def reactions(self, user_id):
        return {video: list(rows) for (user, video), rows in self.reaction_rows.items() if user == user_id}

    def views(self, user_id):
        return {video: view for (user, video), view in self.view_rows.items() if user == user_id}

    def drop_user_rows(self, user_id) -> None:
        for user, video in [key for key in self.favorite_rows if key[0] == user_id]:
            del self.favorite_rows[(user, video)]
            self.favorite_counts[video] = max(self.favorite_counts.get(video, 0) - 1, 0)
        for rows in (self.reaction_rows, self.view_rows):
            for key in [key for key in rows if key[0] == user_id]:
                del rows[key]

    def put_favorite(self, user_id, video_id, created_at) -> None:
        if (user_id, video_id) not in self.favorite_rows:
            self.favorite_counts[video_id] = self.favorite_counts.get(video_id, 0) + 1
        self.favorite_rows[(user_id, video_id)] = created_at

    def put_reactions(self, user_id, video_id, rows) -> None:
        self.reaction_rows[(user_id, video_id)] = list(rows)

    def put_view(self, view) -> None:
        self.view_rows[(view.user_id, view.video_id)] = view

    def reassign_comments(self, from_user_id, to_user_id) -> int:
        changed = 0
        for people in self.comment_authors.values():
            for index, person in enumerate(people):
                if person == from_user_id:
                    people[index] = to_user_id
                    changed += 1
        return changed



class FakeDestinationRepository:
    """In-memory ``DestinationRepository`` (backups, B-080)."""

    def __init__(self, destinations=()) -> None:
        self.destinations = {destination.id: destination for destination in destinations}

    def list(self):
        from dataclasses import replace

        return [replace(destination) for destination in self.destinations.values()]

    def get(self, destination_id):
        from dataclasses import replace

        found = self.destinations.get(destination_id)
        return replace(found) if found is not None else None

    def get_by_name(self, name):
        return next((d for d in self.list() if d.name == name), None)

    def for_kind(self, kind):
        return next((d for d in self.list() if d.serves(kind)), None)

    def save(self, destination) -> None:
        from dataclasses import replace

        self.destinations[destination.id] = replace(destination)

    def remove(self, destination_id) -> None:
        self.destinations.pop(destination_id, None)


class FakeBackupCopyRepository:
    """In-memory ``BackupCopyRepository`` (backups, B-080)."""

    def __init__(self, copies=()) -> None:
        self.copies = {copy.id: copy for copy in copies}

    def of_kind(self, kind):
        from dataclasses import replace

        return sorted((replace(c) for c in self.copies.values() if c.kind == kind), key=lambda c: c.started_at)

    def save(self, copy) -> None:
        from dataclasses import replace

        self.copies[copy.id] = replace(copy)

    def remove(self, copy_id) -> None:
        self.copies.pop(copy_id, None)


class FakeDatabaseBackupTool:
    """``DatabaseBackupTool`` that writes a fixed gzip file and remembers what it loads, or fails like a broken program."""

    def __init__(self, content: bytes = b"-- dump\n", error: str | None = None, load_error: str | None = None) -> None:
        self.content = content
        self.error = error
        self.load_error = load_error
        self.dumps = 0
        self.loaded: list[bytes] = []

    def dump(self, target) -> None:
        import gzip

        from app.modules.backups.domain.ports import DatabaseBackupError

        self.dumps += 1
        with gzip.open(target, "wb") as out:
            out.write(self.content)
            if self.error:
                raise DatabaseBackupError(self.error)

    def load(self, source) -> None:
        import gzip

        from app.modules.backups.domain.ports import DatabaseBackupError

        if self.load_error:
            raise DatabaseBackupError(self.load_error)
        with gzip.open(source, "rb") as reader:
            self.loaded.append(reader.read())
