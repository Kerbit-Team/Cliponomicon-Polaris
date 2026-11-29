"""What the ACL needs to know about a clip (B-068)."""

from app.modules.access.public import ClipFacts
from app.modules.videos.domain.video import Video


def clip_facts(video: Video) -> ClipFacts:
    return ClipFacts(
        id=video.id,
        owner_id=video.owner_id,
        category_ids=frozenset(category.id for category in video.categories),
        tag_ids=frozenset(tag.id for tag in video.tags),
    )
