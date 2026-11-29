"""«Cambio de miniatura» (B-074, decision 36): one step, a frame of the clip or an uploaded image."""

from app.modules.media.public import ExtractThumbnail, NormalizeThumbnail, ThumbnailChangeRequested
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition


def _order(context, attempt):
    common = dict(clip_id=context["clip_id"], request_id=context["request_id"], last_attempt=attempt.last)
    if context.get("upload"):
        return NormalizeThumbnail(upload=context["upload"], **common)
    return ExtractThumbnail(at_seconds=context["at_seconds"], **common)


THUMBNAIL_CHANGE = FlowDefinition(
    name="media.thumbnail.change",
    trigger=ThumbnailChangeRequested,
    # Each request is its own flow: a newer one does not wait, and the older one finds it is no longer the last.
    context=lambda data: {
        "clip_id": data["clip_id"],
        "request_id": data["request_id"],
        "at_seconds": data.get("at_seconds"),
        "upload": data.get("upload"),
    },
    steps=(StepDefinition("make_thumbnail", _order),),
)
