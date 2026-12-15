"""Record views and mark clips as seen or not (B-070, decision 33)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.access.public import Action, CheckAccess, ClipFacts
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError
from app.modules.interactions.domain.ports import ViewRepository
from app.modules.interactions.domain.views import ViewOrigin
from app.modules.videos.public import Clips
from app.shared.domain.actor import Actor
from app.shared.domain.unit_of_work import UnitOfWork

MAX_IDS_PER_REQUEST = 1000


@dataclass(frozen=True)
class MarkedMany:
    marked: int
    skipped: int  # ids that do not exist or that the user may not see


class TrackViews:
    """What a user has seen.

    Why it exists:
        The frontend says when playback starts (decision 33); ``/stream`` is
        not used, because it carries no session and comes in partial requests.
        Every call first checks that the clip exists and may be seen (by the
        ACL, or by a temporary link's grant), and only then skips anonymous
        visitors: so a bad link answers the same with or without a session.

    Raises:
        ClipNotFoundError: no such clip.
        ClipNotVisibleError: the actor may not see it.
    """

    def __init__(
        self,
        clips: Clips,
        views: ViewRepository,
        unit_of_work: UnitOfWork,
        check_access: CheckAccess,
        now: Callable[[], datetime],
    ) -> None:
        self.clips = clips
        self.views = views
        self.unit_of_work = unit_of_work
        self.check_access = check_access
        self.now = now

    def record(self, video_id: UUID, actor: Actor | None, origin: ViewOrigin, device: str | None) -> None:
        self._visible(video_id, actor)
        if actor is None:
            return  # anonymous views leave no row (B-070)
        self.views.record_view(video_id, actor.id, self.now(), origin, (device or "").strip() or None)
        self.unit_of_work.commit()

    def mark(self, video_id: UUID, actor: Actor) -> None:
        self._visible(video_id, actor)
        self.views.mark_seen([video_id], actor.id, self.now())
        self.unit_of_work.commit()

    def unmark(self, video_id: UUID, actor: Actor) -> None:
        # Only that it exists: unmarking a clip the ACL now hides does no harm.
        if self.clips.facts(video_id) is None:
            raise ClipNotFoundError
        self.views.unmark(video_id, actor.id)
        self.unit_of_work.commit()

    def mark_many(self, actor: Actor, video_ids: list[UUID] | None) -> MarkedMany:
        """Mark ``video_ids``, or every clip the actor may see now when ``None`` (plan answer)."""
        wanted = list(dict.fromkeys(video_ids)) if video_ids is not None else None
        visible = self.clips.visible_ids(self.check_access.view_filter(actor), wanted)
        self.views.mark_seen(visible, actor.id, self.now())
        self.unit_of_work.commit()
        return MarkedMany(marked=len(visible), skipped=len(wanted) - len(visible) if wanted is not None else 0)

    def _visible(self, video_id: UUID, actor: Actor | None) -> ClipFacts:
        clip = self.clips.facts(video_id)
        if clip is None:
            raise ClipNotFoundError
        if not self.check_access.can(actor, Action.VIEW, clip):
            raise ClipNotVisibleError
        return clip
