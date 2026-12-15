"""What other modules (and app.bootstrap) may use from interactions."""

from pydantic import BaseModel

from app.modules.interactions.domain.jobs import MergeUserInteractions  # noqa: F401 (public: orders interactions runs)
from app.modules.settings.public import Field, SettingsSection


# Also part of the clip that ``videos`` returns: one class, so the OpenAPI has one schema. A docstring would show there.
class VideoReactionCountResponse(BaseModel):
    type: str
    count: int


class InteractionsSettings(SettingsSection):
    """Configuration of favorites, reactions and comments (decision 32a; before: MAX_VIDEO_REACTIONS_PER_USER)."""

    section_key = "interactions"
    section_title = "Interacciones"

    max_reactions_per_user: int = Field(
        2,
        ge=1,
        le=20,
        title="Reacciones por usuario",
        description="Máximo de tipos de reacción distintos que una persona puede dejar en un mismo vídeo.",
    )
    max_comment_length: int = Field(
        2000,
        ge=1,
        le=10000,
        title="Longitud máxima",
        description="De un comentario, en caracteres, sin contar los espacios de los extremos. Afecta a los comentarios nuevos y a las ediciones.",
    )
