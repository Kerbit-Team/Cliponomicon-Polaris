from app.modules.access.public import CheckAccess
from app.modules.videos.domain.ports import InteractionsOfClips, VideoListFilters, VideoListResult, VideoRepository
from app.shared.domain.actor import Actor


class ListFavorites:
    """A user's favorite clips, the last one marked first.

    Why it exists:
        ``interactions`` knows the favorites and their order, and ``videos`` the
        clips and who may see them. A clip the user may no longer see is left
        out of the page and of the total, but stays a favorite (B-068, B-099).
    """

    def __init__(
        self, video_repository: VideoRepository, check_access: CheckAccess, interactions: InteractionsOfClips
    ) -> None:
        self.video_repository = video_repository
        self.check_access = check_access
        self.interactions = interactions

    def execute(self, current_user: Actor, *, limit: int, offset: int) -> VideoListResult:
        favorite_ids = self.interactions.favorite_ids(current_user.id)
        visible = set(self.video_repository.visible_ids(self.check_access.view_filter(current_user), favorite_ids))
        ordered = [video_id for video_id in favorite_ids if video_id in visible]
        page = ordered[offset : offset + limit]
        if not page:
            return VideoListResult(items=[], total=len(ordered))
        found = self.video_repository.list_visible(
            filters=VideoListFilters(only_ids=frozenset(page)), limit=len(page), offset=0
        )
        by_id = {video.id: video for video in found.items}
        return VideoListResult(items=[by_id[video_id] for video_id in page if video_id in by_id], total=len(ordered))
