"""When a clip is deleted, media removes its files (step 1.6b, the first real flow)."""

from app.modules.media.public import DeleteClipFiles
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.videos.public import ClipDeleted

CLIP_DELETION = FlowDefinition(
    name="videos.clip.deletion",
    trigger=ClipDeleted,
    context=lambda data: {"clip_id": data["clip_id"]},
    steps=(StepDefinition("delete_files", lambda context, attempt: DeleteClipFiles(clip_id=context["clip_id"])),),
)
