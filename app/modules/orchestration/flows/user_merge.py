"""When two accounts are merged (B-082, decision 40), each module moves what the removed one had, then it goes.

Order: the clips first, so clippers recounts the survivor with them; the account is deleted last, because
deleting it earlier would cascade to its clips, favourites and comments.
"""

from app.modules.access.public import MergeUserAccess
from app.modules.accounts.public import DeleteMergedUser, UsersMerged
from app.modules.clippers.public import MergeClipperProfiles
from app.modules.interactions.public import MergeUserInteractions
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.videos.public import ReassignClips


def _pair(order):
    return lambda context, attempt: order(survivor_id=context["survivor_id"], removed_id=context["removed_id"])


USER_MERGE = FlowDefinition(
    name="accounts.users.merge",
    trigger=UsersMerged,
    context=lambda data: {"survivor_id": data["survivor_id"], "removed_id": data["removed_id"]},
    steps=(
        StepDefinition("reassign_clips", _pair(ReassignClips)),
        StepDefinition("merge_interactions", _pair(MergeUserInteractions)),
        StepDefinition("merge_access", _pair(MergeUserAccess)),
        StepDefinition("merge_clipper", _pair(MergeClipperProfiles)),
        StepDefinition("delete_removed", _pair(DeleteMergedUser)),
    ),
)
