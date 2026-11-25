from app.modules.settings.application.errors import UnknownSectionError
from app.modules.settings.domain.section import SettingsSection


class SectionRegistry:
    """The configuration sections of the instance, registered at startup by ``app.bootstrap``."""

    def __init__(self) -> None:
        self._sections: dict[str, type[SettingsSection]] = {}

    def register(self, *sections: type[SettingsSection]) -> None:
        for section in sections:
            existing = self._sections.get(section.section_key)
            if existing is not None and existing is not section:
                raise ValueError(f"Two settings sections use the key '{section.section_key}'")
            self._sections[section.section_key] = section

    def all(self) -> list[type[SettingsSection]]:
        return list(self._sections.values())

    def get(self, section_key: str) -> type[SettingsSection]:
        try:
            return self._sections[section_key]
        except KeyError as error:
            raise UnknownSectionError(section_key) from error
