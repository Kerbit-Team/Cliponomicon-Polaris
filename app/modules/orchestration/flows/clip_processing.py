"""A clip is processed when it is uploaded, or again when someone asks for it; then Discord hears about it (B-089)."""

from app.modules.media.public import NotifyClipReady, ProcessClip, ProcessingRequested
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition
from app.modules.videos.public import ClipCreated

CLIP_PROCESSING = FlowDefinition(
    name="media.clip.processing",
    trigger=(ClipCreated, ProcessingRequested),
    context=lambda data: {"clip_id": data["clip_id"]},
    # A second request while one runs (the resume command twice, an upload and a resume) is ignored:
    # it would only send Discord the same notice again.
    one_running_per_context=True,
    steps=(
        StepDefinition(
            "process",
            lambda context, attempt: ProcessClip(
                clip_id=context["clip_id"], attempt=attempt.number, last_attempt=attempt.last
            ),
        ),
        # Its own step, so a failed notice is retried without transcoding the clip again.
        StepDefinition("notify_discord", lambda context, attempt: NotifyClipReady(clip_id=context["clip_id"])),
    ),
)
