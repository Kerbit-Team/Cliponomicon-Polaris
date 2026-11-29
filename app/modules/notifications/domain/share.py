"""What a shared clip shows outside (decision 43): its card, or a generic one."""

from dataclasses import dataclass
from uuid import UUID

PRIVATE_TITLE = "Clip privado"


@dataclass(frozen=True)
class ShareCard:
    """A clip that an anonymous visitor may view and embed, and that is ready: the only one with a full card."""

    clip_id: UUID
    title: str
    owner_name: str
    width: int | None
    height: int | None
    has_thumbnail: bool


def frontend_url(template: str | None, clip_id: UUID) -> str | None:
    """The clip's page in the frontend, from the setting with ``{id}``; None when it is not set."""
    return template.replace("{id}", str(clip_id)) if template else None
