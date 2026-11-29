"""The carousel chosen at midnight goes to Discord's carousel webhook (B-078, B-079)."""

from app.modules.discovery.public import CarouselSelected
from app.modules.notifications.public import NotifyCarousel
from app.modules.orchestration.domain.flows import FlowDefinition, StepDefinition

CAROUSEL_NOTICE = FlowDefinition(
    name="notifications.discord.carousel",
    trigger=CarouselSelected,
    context=lambda data: {"day": data["day"], "clip_ids": data["clip_ids"]},
    steps=(
        StepDefinition(
            "post",
            lambda context, attempt: NotifyCarousel(
                day=context["day"], clip_ids=context["clip_ids"], last_attempt=attempt.last
            ),
        ),
    ),
)
