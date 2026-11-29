from datetime import date as calendar_date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.access.public import (
    AccessRule,
    Action,
    Effect,
    LinkAudience,
    LinkStatus,
    NewLink,
    RuleSpec,
    Subject,
    SubjectType,
    TemporaryLink,
)
from app.shared.domain.actor import Actor
from app.modules.catalog.entrypoints.schemas import VideoCategoryResponse, VideoTagResponse
from app.modules.interactions.entrypoints.schemas import VideoReactionCountResponse
from app.modules.videos.domain.ports import VideoListResult
from app.modules.videos.domain.video import (
    Video,
    VideoOwner,
    can_delete_video,
    can_edit_video,
    video_popularity_score,
)
from app.modules.media.domain.media import (
    VideoAspectRatio,
    VideoProcessingError,
    VideoProcessingStatus,
    VideoVariant,
    VideoVariantType,
)
from app.modules.settings.public import read_settings
from app.modules.videos.public import VideosSettings


class VideoOwnerResponse(BaseModel):
    id: UUID
    username: str
    display_name: str | None

    @classmethod
    def from_domain(cls, owner: VideoOwner) -> "VideoOwnerResponse":
        return cls(
            id=owner.id,
            username=owner.username,
            display_name=owner.display_name,
        )


class VideoVariantResponse(BaseModel):
    id: UUID
    variant_type: VideoVariantType
    codec: str
    container: str
    width: int
    height: int
    bitrate_kbps: int | None
    size_bytes: int
    path: str

    @classmethod
    def from_domain(cls, variant: VideoVariant) -> "VideoVariantResponse":
        return cls(
            id=variant.id,
            variant_type=variant.variant_type,
            codec=variant.codec,
            container=variant.container,
            width=variant.width,
            height=variant.height,
            bitrate_kbps=variant.bitrate_kbps,
            size_bytes=variant.size_bytes,
            path=variant.path,
        )


class VideoProcessingErrorResponse(BaseModel):
    id: UUID
    video_id: UUID
    attempt: int
    error_type: str
    error_message: str
    job_id: str | None
    duration_ms: float | None
    created_at: datetime

    @classmethod
    def from_domain(cls, error: VideoProcessingError) -> "VideoProcessingErrorResponse":
        return cls(
            id=error.id,
            video_id=error.video_id,
            attempt=error.attempt,
            error_type=error.error_type,
            error_message=error.error_message,
            job_id=error.job_id,
            duration_ms=error.duration_ms,
            created_at=error.created_at,
        )


class VideoSummaryResponse(BaseModel):
    id: UUID
    title: str
    description: str
    owner: VideoOwnerResponse
    edited: bool
    edited_at: datetime | None
    processing_status: VideoProcessingStatus
    latest_processing_error: VideoProcessingErrorResponse | None
    favorite_count: int
    comment_count: int = 0
    popularity_score: int
    categories: list[VideoCategoryResponse]
    tags: list[VideoTagResponse]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, video: Video) -> "VideoSummaryResponse":
        return cls(
            id=video.id,
            title=video.title,
            description=video.description,
            owner=VideoOwnerResponse.from_domain(
                video.owner
                or VideoOwner(
                    id=video.owner_id,
                    username="-",
                    display_name=None,
                )
            ),
            edited=video.edited,
            edited_at=video.edited_at,
            processing_status=video.processing_status,
            latest_processing_error=(
                VideoProcessingErrorResponse.from_domain(video.latest_processing_error)
                if video.latest_processing_error is not None
                else None
            ),
            favorite_count=video.favorite_count,
            comment_count=video.comment_count,
            popularity_score=video_popularity_score(video),
            categories=[
                VideoCategoryResponse.from_domain(category)
                for category in video.categories
            ],
            tags=[VideoTagResponse.from_domain(tag) for tag in video.tags],
            created_at=video.created_at,
            updated_at=video.updated_at,
        )


class VideoDetailResponse(VideoSummaryResponse):
    original_filename: str
    playback_url: str | None
    clip_url: str
    download_url: str
    thumbnail_url: str | None
    # A thumbnail change (B-074): ``pending`` while one is on its way, ``failed`` if the last one failed; the
    # previous thumbnail is served meanwhile. ``thumbnail_url`` carries ``?v=`` so a new one is not taken from cache.
    thumbnail_status: str = "ready"
    thumbnail_error: str | None = None
    aspect_ratio: VideoAspectRatio | None
    width: int | None
    height: int | None
    duration_seconds: float | None
    source_created_at: datetime | None
    thumbnail_path: str | None
    variants: list[VideoVariantResponse]
    is_owner: bool
    can_edit: bool
    can_delete: bool
    is_favorite: bool
    reactions: list[VideoReactionCountResponse]
    # Only with a session (decision 33); null for anonymous visitors.
    seen: bool | None = None
    seen_at: datetime | None = None

    @classmethod
    def from_domain(
        cls,
        video: Video,
        *,
        current_user: Actor | None,
        is_favorite: bool,
        reaction_counts: dict[str, int],
        seen_at_by_video: dict[UUID, datetime | None] | None = None,
    ) -> "VideoDetailResponse":
        """``seen_at_by_video``: the clips the user has as seen; ``None`` leaves ``seen`` empty (anonymous)."""
        return cls(
            **VideoSummaryResponse.from_domain(video).model_dump(),
            original_filename=video.original_filename,
            playback_url=(
                f"/videos/{video.id}/stream"
                if video.processing_status == VideoProcessingStatus.READY
                and video.variants
                else None
            ),
            clip_url=f"/clip/{video.id}",
            download_url=f"/videos/{video.id}/download",
            thumbnail_status=video.thumbnail_status,
            thumbnail_error=video.thumbnail_error,
            thumbnail_url=(
                f"/videos/{video.id}/thumbnail?v={video.thumbnail_version}"
                if video.thumbnail_path is not None
                else None
            ),
            aspect_ratio=video.aspect_ratio,
            width=video.width,
            height=video.height,
            duration_seconds=video.duration_seconds,
            source_created_at=video.source_created_at,
            thumbnail_path=video.thumbnail_path,
            variants=[
                VideoVariantResponse.from_domain(variant)
                for variant in video.variants
            ],
            is_owner=current_user is not None and current_user.id == video.owner_id,
            can_edit=can_edit_video(video, current_user),
            can_delete=can_delete_video(video, current_user),
            is_favorite=is_favorite,
            reactions=[
                VideoReactionCountResponse(type=reaction_type, count=count)
                for reaction_type, count in sorted(reaction_counts.items())
            ],
            seen=(video.id in seen_at_by_video) if seen_at_by_video is not None else None,
            seen_at=seen_at_by_video.get(video.id) if seen_at_by_video is not None else None,
        )


class CarouselResponse(BaseModel):
    """Today's carousel (B-078): the local day of the selection and its clips, as in ``/videos``, in order."""

    date: calendar_date
    items: list[VideoDetailResponse]


class VideoListResponse(BaseModel):
    items: list[VideoDetailResponse]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_result(
        cls,
        result: VideoListResult,
        *,
        limit: int,
        offset: int,
        current_user: Actor | None,
        favorites_by_video_id: dict[UUID, bool] | None = None,
        reaction_counts_by_video_id: dict[UUID, dict[str, int]] | None = None,
        seen_at_by_video: dict[UUID, datetime | None] | None = None,
    ) -> "VideoListResponse":
        favorites_by_video_id = favorites_by_video_id or {}
        reaction_counts_by_video_id = reaction_counts_by_video_id or {}

        return cls(
            items=[
                VideoDetailResponse.from_domain(
                    video,
                    current_user=current_user,
                    is_favorite=favorites_by_video_id.get(video.id, False),
                    reaction_counts=reaction_counts_by_video_id.get(video.id, {}),
                    seen_at_by_video=seen_at_by_video,
                )
                for video in result.items
            ],
            total=result.total,
            limit=limit,
            offset=offset,
        )


class BulkVideoUploadItemRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    category_ids: list[UUID] = Field(default_factory=list)
    tag_ids: list[UUID] = Field(default_factory=list)

    @field_validator("title", mode="before")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("value cannot be blank")
        return text

    @field_validator("tag_ids", mode="after")
    @classmethod
    def tag_ids_must_fit_limit(cls, value: list[UUID]) -> list[UUID]:
        tag_ids = list(dict.fromkeys(value))
        if len(tag_ids) > read_settings(VideosSettings).max_tags_per_video:
            raise ValueError("too many tags")
        return tag_ids


class BulkVideoUploadResponse(BaseModel):
    items: list[VideoDetailResponse]
    total: int


class VideoUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    edited: bool | None = None
    category_ids: list[UUID] | None = None
    tag_ids: list[UUID] | None = None
    source_created_at: datetime | None = None

    @field_validator("title", "description", mode="before")
    @classmethod
    def text_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value

        text = value.strip()
        if not text:
            raise ValueError("value cannot be blank")
        return text

    @field_validator("tag_ids", mode="after")
    @classmethod
    def tag_ids_must_fit_limit(cls, value: list[UUID] | None) -> list[UUID] | None:
        if value is None:
            return value

        tag_ids = list(dict.fromkeys(value))
        if len(tag_ids) > read_settings(VideosSettings).max_tags_per_video:
            raise ValueError("too many tags")
        return tag_ids




class AccessRuleRequest(BaseModel):
    """One rule of a clip (the ACL, B-068): who, allow or block, and which action."""

    subject: SubjectType
    user_id: UUID | None = None  # only with ``subject: user``
    effect: Effect
    action: Action

    @model_validator(mode="after")
    def user_id_goes_with_a_user(self) -> "AccessRuleRequest":
        if (self.subject == SubjectType.USER) != (self.user_id is not None):
            raise ValueError("user_id is required with subject user, and only then")
        return self

    def to_spec(self) -> RuleSpec:
        return RuleSpec(Subject(self.subject, self.user_id), self.effect, self.action)


class AccessRuleResponse(BaseModel):
    """A rule of a clip as the API shows it (B-068, phase C)."""

    id: UUID
    subject: SubjectType
    user_id: UUID | None
    effect: Effect
    action: Action
    created_by: UUID | None
    created_at: datetime | None

    @classmethod
    def from_domain(cls, rule: AccessRule) -> "AccessRuleResponse":
        return cls(
            id=rule.id,
            subject=rule.subject.type,
            user_id=rule.subject.user_id,
            effect=rule.effect,
            action=rule.action,
            created_by=rule.created_by,
            created_at=rule.created_at,
        )


class TemporaryLinkRequest(BaseModel):
    """A new temporary link of a clip (B-069): who may use it, what it allows and for how long."""

    audience: LinkAudience
    actions: list[Action] = Field(min_length=1)
    expires_in_hours: int | None = Field(default=None, ge=1)  # None: the default of «Configuración»

    @field_validator("actions")
    @classmethod
    def view_and_no_repeats(cls, actions: list[Action]) -> list[Action]:
        if len(set(actions)) != len(actions):
            raise ValueError("actions must not repeat")
        if Action.VIEW not in actions:
            raise ValueError("actions must include view: without it, no other action works")
        return actions

    def to_new_link(self) -> NewLink:
        return NewLink(self.audience, frozenset(self.actions), self.expires_in_hours)


class TemporaryLinkResponse(BaseModel):
    """A temporary link as the API shows it. ``code`` comes only in the answer that creates it."""

    id: UUID
    video_id: UUID
    code: str | None = None
    code_prefix: str
    audience: LinkAudience
    actions: list[Action]
    status: LinkStatus
    expires_at: datetime
    revoked_at: datetime | None
    uses: int
    last_used_at: datetime | None
    created_by: UUID
    created_at: datetime

    @classmethod
    def from_domain(cls, link: TemporaryLink, now: datetime) -> "TemporaryLinkResponse":
        return cls(
            id=link.id,
            video_id=link.clip_id,
            code=link.code,
            code_prefix=link.code_prefix,
            audience=link.audience,
            actions=sorted(link.actions, key=list(Action).index),
            status=link.status(now),
            expires_at=link.expires_at,
            revoked_at=link.revoked_at,
            uses=link.uses,
            last_used_at=link.last_used_at,
            created_by=link.created_by,
            created_at=link.created_at,
        )


class TemporaryLinkListResponse(BaseModel):
    items: list[TemporaryLinkResponse]
    total: int
    limit: int
    offset: int


class LinkedVideoResponse(VideoDetailResponse):
    """A clip opened through a temporary link (B-069): the detail and what the link allows."""

    link_actions: list[Action]
    link_expires_at: datetime
