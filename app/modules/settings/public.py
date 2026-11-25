"""What other modules may use from settings (decision 1: only through public.py).

A module declares its section here-like in its own ``public.py``::

    class VideosSettings(SettingsSection):
        section_key = "videos"
        section_title = "Vídeos"
        max_tags: int = Field(6, ge=0, le=50, title="Máximo de tags", description="…")

and reads it with ``read_settings(VideosSettings).max_tags``. ``app.bootstrap`` registers
every section so the backoffice can show it.
"""

from typing import TypeVar

from pydantic import Field, SecretStr

from app.modules.settings.domain.section import SettingsSection
from app.modules.settings.wiring import section_registry, settings_store

__all__ = ["Field", "SecretStr", "SettingsSection", "read_settings", "register_sections"]

S = TypeVar("S", bound=SettingsSection)


def read_settings(section: type[S]) -> S:
    """The current values of a section, from memory (never a query on the hot path)."""
    return settings_store.get(section)


def register_sections(*sections: type[SettingsSection]) -> None:
    section_registry.register(*sections)
