import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.modules.admin.entrypoints.schemas import (
    AdminDashboardResponse,
    AdminDashboardTotalsResponse,
    AdminProcessingErrorResponse,
    AdminRawLogLineResponse,
    AdminUserDetailResponse,
    AdminServiceStatusResponse,
    AdminUserResponse,
    AdminVideoDetailResponse,
    AdminVideoSummaryResponse,
    AdminVideoVariantResponse,
    AdminWorkerEventResponse,
)
from app.modules.media.public import WorkerEvent, WorkerEventFilters, WorkerEventLog
from app.modules.accounts.infrastructure.models import UserModel
from app.modules.videos.domain.ports import VIDEO_LIST_DEFAULT_SORT_BY
from app.modules.media.domain.media import VideoProcessingStatus
from app.modules.videos.infrastructure.models import (
    VideoCategoryAssignmentModel,
    VideoModel,
    VideoTagAssignmentModel,
)

ADMIN_VIDEO_SORT_COLUMNS = {
    "created_at": VideoModel.created_at,
    "source_created_at": VideoModel.source_created_at,
    "updated_at": VideoModel.updated_at,
    "title": VideoModel.title,
    "favorite_count": VideoModel.favorite_count,
    "duration_seconds": VideoModel.duration_seconds,
}


class AdminReadModel:
    def dashboard(self) -> AdminDashboardResponse:
        raise NotImplementedError

    def list_videos(
        self,
        *,
        status: VideoProcessingStatus | None = None,
        title: str | None = None,
        owner_id: UUID | None = None,
        owner: str | None = None,
        visibility: str | None = None,
        sort_by: str = VIDEO_LIST_DEFAULT_SORT_BY,
        sort_direction: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> list[AdminVideoSummaryResponse]:
        raise NotImplementedError

    def get_video(self, video_id: UUID) -> AdminVideoDetailResponse | None:
        raise NotImplementedError

    def worker_events(
        self,
        *,
        video_id: UUID | None = None,
        job_id: str | None = None,
        level: str | None = None,
        event_type: str | None = None,
        worker_name: str | None = None,
        search: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AdminWorkerEventResponse]:
        raise NotImplementedError

    def users(
        self,
        *,
        username: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> list[AdminUserResponse]:
        raise NotImplementedError

    def get_user(self, user_id: UUID) -> AdminUserDetailResponse | None:
        raise NotImplementedError


    def raw_logs(
        self,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> list[AdminRawLogLineResponse]:
        raise NotImplementedError


@dataclass(frozen=True)
class DashboardSources:
    """Where the dashboard reads what RQ used to tell it (step 1.8b); each one may fail on its own.

    ``queued_jobs``: orders waiting in NATS (raises if NATS does not answer).
    ``dead_processing_flows``: processing flows that ran out of attempts.
    ``running_supervisors``: supervisors with a recent heartbeat.
    ``redis_problem``: None if Redis answers, otherwise why not.
    """

    queued_jobs: Callable[[], int]
    dead_processing_flows: Callable[[], int]
    running_supervisors: Callable[[], int]
    redis_problem: Callable[[], str | None]


class SqlAlchemyAdminReadModel(AdminReadModel):
    def __init__(self, session: Session, sources: DashboardSources, worker_event_log: WorkerEventLog) -> None:
        self.session = session
        self.sources = sources
        self.worker_event_log = worker_event_log

    def dashboard(self) -> AdminDashboardResponse:
        """The same response as with RQ, filled from the orchestrator, NATS and the heartbeats (step 1.8b).

        Why it exists:
            The frontend reads these fields; the contract was kept on purpose.
            ``activeJobs`` is now the clips being processed and ``failedJobs``
            the dead processing flows. A NATS that does not answer leaves
            ``queuedJobs`` at 0 and the «Worker» service in warning.
        """
        counts = self._video_status_counts()
        try:
            queued_jobs, nats_problem = self.sources.queued_jobs(), None
        except Exception as error:
            queued_jobs, nats_problem = 0, type(error).__name__
        dead_flows = self.sources.dead_processing_flows()
        supervisors = self.sources.running_supervisors()
        if nats_problem is not None:
            worker_status, worker_detail = "warning", f"NATS unavailable ({nats_problem})"
        elif supervisors == 0:
            worker_status, worker_detail = "warning", "No supervisor running"
        else:
            worker_status = "ok"
            worker_detail = f"{supervisors} supervisors, {queued_jobs} queued, {dead_flows} dead flows"
        redis_problem = self.sources.redis_problem()
        services = [
            AdminServiceStatusResponse(name="API", status="ok", detail="Responding"),
            AdminServiceStatusResponse(name="MySQL", status="ok", detail="Session ready"),
            AdminServiceStatusResponse(
                name="Redis", status="ok" if redis_problem is None else "down", detail=redis_problem or "Healthy"
            ),
            AdminServiceStatusResponse(name="Worker", status=worker_status, detail=worker_detail),
        ]

        return AdminDashboardResponse(
            totals=AdminDashboardTotalsResponse(
                videos=sum(counts.values()),
                pending=counts[VideoProcessingStatus.PENDING.value],
                processing=counts[VideoProcessingStatus.PROCESSING.value],
                ready=counts[VideoProcessingStatus.READY.value],
                failed=counts[VideoProcessingStatus.FAILED.value],
                queued_jobs=queued_jobs,
                active_jobs=counts[VideoProcessingStatus.PROCESSING.value],
                failed_jobs=dead_flows,
            ),
            services=services,
            recent_failures=self.list_videos(
                status=VideoProcessingStatus.FAILED,
                limit=5,
            ),
            recent_uploads=self.list_videos(limit=5),
        )

    def list_videos(
        self,
        *,
        status: VideoProcessingStatus | None = None,
        title: str | None = None,
        owner_id: UUID | None = None,
        owner: str | None = None,
        visibility: str | None = None,
        sort_by: str = VIDEO_LIST_DEFAULT_SORT_BY,
        sort_direction: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> list[AdminVideoSummaryResponse]:
        statement = (
            select(VideoModel)
            .options(
                selectinload(VideoModel.owner),
                selectinload(VideoModel.processing_errors),
            )
            .order_by(*self._video_order_by(sort_by, sort_direction))
            .limit(limit)
            .offset(offset)
        )
        conditions = []
        if status is not None:
            conditions.append(VideoModel.processing_status == status.value)
        if title:
            conditions.append(VideoModel.title.ilike(f"%{title}%"))
        if owner_id is not None:
            conditions.append(VideoModel.owner_id == str(owner_id))
        if owner:
            conditions.append(VideoModel.owner.has(UserModel.username.ilike(f"%{owner}%")))
        if visibility == "public":
            conditions.append(VideoModel.is_registered_only.is_(False))
        if visibility == "registered":
            conditions.append(VideoModel.is_registered_only.is_(True))
        if conditions:
            statement = statement.where(*conditions)

        return [self._video_summary(model) for model in self.session.scalars(statement).all()]

    def _video_order_by(self, sort_by: str, sort_direction: str) -> list:
        sort_column = ADMIN_VIDEO_SORT_COLUMNS.get(
            sort_by,
            ADMIN_VIDEO_SORT_COLUMNS[VIDEO_LIST_DEFAULT_SORT_BY],
        )
        sort_expression = (
            sort_column.asc()
            if sort_direction == "asc"
            else sort_column.desc()
        )

        return [
            sort_column.is_(None).asc(),
            sort_expression,
            VideoModel.id.asc(),
        ]

    def get_video(self, video_id: UUID) -> AdminVideoDetailResponse | None:
        statement = (
            select(VideoModel)
            .where(VideoModel.id == str(video_id))
            .options(
                selectinload(VideoModel.owner),
                selectinload(VideoModel.processing_errors),
                selectinload(VideoModel.variants),
                selectinload(VideoModel.category_assignments).selectinload(
                    VideoCategoryAssignmentModel.category,
                ),
                selectinload(VideoModel.tag_assignments).selectinload(
                    VideoTagAssignmentModel.tag,
                ),
            )
        )
        model = self.session.scalar(statement)
        if model is None:
            return None

        summary = self._video_summary(model)
        return AdminVideoDetailResponse(
            **summary.model_dump(),
            original_filename=model.original_filename,
            width=model.width,
            height=model.height,
            thumbnail_path=model.thumbnail_path,
            variants=[
                AdminVideoVariantResponse(
                    type=variant.variant_type,
                    codec=variant.codec,
                    width=variant.width,
                    height=variant.height,
                    size_bytes=variant.size_bytes,
                )
                for variant in model.variants
            ],
        )

    def worker_events(
        self,
        *,
        video_id: UUID | None = None,
        job_id: str | None = None,
        level: str | None = None,
        event_type: str | None = None,
        worker_name: str | None = None,
        search: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AdminWorkerEventResponse]:
        filters = WorkerEventFilters(
            video_id=video_id,
            job_id=job_id,
            level=level,
            event_type=event_type,
            worker_name=worker_name,
            search=search,
            created_from=created_from,
            created_to=created_to,
        )
        page = self.worker_event_log.list(filters, limit=limit, offset=offset)
        return [_worker_event_response(event) for event in page.items]

    def users(
        self,
        *,
        username: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> list[AdminUserResponse]:
        video_counts = {
            owner_id: count
            for owner_id, count in self.session.execute(
                select(VideoModel.owner_id, func.count(VideoModel.id)).group_by(
                    VideoModel.owner_id,
                )
            )
        }
        statement = select(UserModel).order_by(UserModel.created_at.desc())
        conditions = []
        if username:
            conditions.append(UserModel.username.ilike(f"%{username}%"))
        if role:
            conditions.append(UserModel.role == role)
        if is_active is not None:
            conditions.append(UserModel.is_active.is_(is_active))
        if conditions:
            statement = statement.where(*conditions)
        return [
            self._user_summary(model, video_counts.get(model.id, 0))
            for model in self.session.scalars(statement).all()
        ]

    def get_user(self, user_id: UUID) -> AdminUserDetailResponse | None:
        model = self.session.scalar(select(UserModel).where(UserModel.id == str(user_id)))
        if model is None:
            return None

        video_count = self.session.scalar(
            select(func.count(VideoModel.id)).where(VideoModel.owner_id == model.id),
        )
        recent_videos = self.list_videos(owner_id=user_id, limit=5)
        summary = self._user_summary(model, int(video_count or 0))
        return AdminUserDetailResponse(
            **summary.model_dump(),
            oidc_subject=model.oidc_subject,
            oidc_groups=self._oidc_groups(model),
            last_login_at=model.last_login_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
            recent_videos=recent_videos,
        )

    def raw_logs(
        self,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> list[AdminRawLogLineResponse]:
        page = self.worker_event_log.list(WorkerEventFilters(), limit=limit, offset=offset)
        return [
            AdminRawLogLineResponse(
                line=(
                    f"event={event.event_type} level={event.level} "
                    f"worker={event.worker_name} video_id={event.video_id or '-'} "
                    f"job_id={event.job_id or '-'} message=\"{event.message}\""
                ),
                source="worker_events",
                created_at=event.created_at,
            )
            for event in page.items
        ]

    def _user_summary(self, model: UserModel, video_count: int) -> AdminUserResponse:
        return AdminUserResponse(
            id=UUID(model.id),
            username=model.username,
            display_name=model.display_name,
            auth_provider=model.auth_provider,
            oidc_email=model.oidc_email,
            oidc_name=model.oidc_name,
            role=model.role,
            is_active=model.is_active,
            video_count=video_count,
        )

    def _oidc_groups(self, model: UserModel) -> list[str]:
        if not model.oidc_groups:
            return []
        try:
            decoded = json.loads(model.oidc_groups)
        except json.JSONDecodeError:
            return []
        if not isinstance(decoded, list):
            return []
        return [str(group) for group in decoded if str(group).strip()]

    def _video_status_counts(self) -> dict[str, int]:
        counts = {
            VideoProcessingStatus.PENDING.value: 0,
            VideoProcessingStatus.PROCESSING.value: 0,
            VideoProcessingStatus.READY.value: 0,
            VideoProcessingStatus.FAILED.value: 0,
        }
        statement = select(VideoModel.processing_status, func.count(VideoModel.id)).group_by(
            VideoModel.processing_status,
        )
        for status, count in self.session.execute(statement):
            counts[status] = count
        return counts

    def _video_summary(self, model: VideoModel) -> AdminVideoSummaryResponse:
        latest_error = model.processing_errors[-1] if model.processing_errors else None
        return AdminVideoSummaryResponse(
            id=UUID(model.id),
            title=model.title,
            owner_username=model.owner.username if model.owner is not None else "-",
            owner_id=UUID(model.owner_id),
            processing_status=VideoProcessingStatus(model.processing_status),
            visibility="registered" if model.is_registered_only else "public",
            duration_seconds=model.duration_seconds,
            source_created_at=model.source_created_at,
            created_at=model.created_at,
            latest_processing_error=(
                AdminProcessingErrorResponse(
                    id=UUID(latest_error.id),
                    video_id=UUID(latest_error.video_id),
                    attempt=latest_error.attempt,
                    error_type=latest_error.error_type,
                    error_message=latest_error.error_message,
                    job_id=latest_error.job_id,
                    duration_ms=latest_error.duration_ms,
                    created_at=latest_error.created_at,
                )
                if latest_error is not None
                else None
            ),
        )


def _worker_event_response(event: WorkerEvent) -> AdminWorkerEventResponse:
    return AdminWorkerEventResponse(
        id=event.id,
        event_type=event.event_type,
        level=event.level,
        message=event.message,
        video_id=event.video_id,
        job_id=event.job_id,
        worker_name=event.worker_name,
        metadata=event.metadata,
        created_at=event.created_at,
    )
