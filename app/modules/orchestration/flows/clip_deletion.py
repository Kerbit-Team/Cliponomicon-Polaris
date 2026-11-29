"""When a clip is deleted, media removes its files (step 1.6b, the first real flow) and access its rules (B-068)."""

from app.modules.access.public import DeleteClipRules
from app.modules.media.public import DeleteClipFiles
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.videos.public import ClipDeleted

CLIP_DELETION = FlowDefinition(
    name="videos.clip.deletion",
    trigger=ClipDeleted,
    context=lambda data: {"clip_id": data["clip_id"]},
    steps=(
        StepDefinition("delete_files", lambda context, attempt: DeleteClipFiles(clip_id=context["clip_id"])),
        StepDefinition("delete_access_rules", lambda context, attempt: DeleteClipRules(clip_id=context["clip_id"])),
    ),
)
