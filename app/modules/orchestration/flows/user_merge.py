"""When two accounts are merged (B-082, decision 40), accounts deletes the removed one last.

The steps where each module moves what the removed account had go before ``delete_removed``: deleting the
account earlier would cascade to its clips, favourites and comments.
"""

from app.modules.accounts.public import DeleteMergedUser, UsersMerged
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition

USER_MERGE = FlowDefinition(
    name="accounts.users.merge",
    trigger=UsersMerged,
    context=lambda data: {"survivor_id": data["survivor_id"], "removed_id": data["removed_id"]},
    steps=(
        StepDefinition(
            "delete_removed",
            lambda context, attempt: DeleteMergedUser(
                survivor_id=context["survivor_id"], removed_id=context["removed_id"]
            ),
        ),
    ),
)
