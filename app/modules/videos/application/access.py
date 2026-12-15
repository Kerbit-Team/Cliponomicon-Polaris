"""What the ACL needs to know about a clip (B-068)."""

from app.modules.access.public import ClipFacts
from app.modules.videos.domain.video import Video


def clip_facts(video: Video) -> ClipFacts:
    return ClipFacts(
        id=video.id,
        owner_id=video.owner_id,
        category_ids=frozenset(video.category_ids),
        tag_ids=frozenset(video.tag_ids),
    )
