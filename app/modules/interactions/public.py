"""What other modules (and app.bootstrap) may use from interactions."""

from app.modules.settings.public import Field, SettingsSection


class InteractionsSettings(SettingsSection):
    """Configuration of favorites and reactions (decision 32a; before: MAX_VIDEO_REACTIONS_PER_USER)."""

    section_key = "interactions"
    section_title = "Interacciones"

    max_reactions_per_user: int = Field(
        2,
        ge=1,
        le=20,
        title="Máximo de reacciones por usuario",
        description="Tipos de reacción distintos que una persona puede dejar en un mismo vídeo.",
    )
