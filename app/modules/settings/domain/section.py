from typing import Any, ClassVar, get_args

from pydantic import BaseModel, ConfigDict, SecretStr


class SettingsSection(BaseModel):
    """Base class of a module's configuration section (decision 32a).

    Why it exists:
        Each module declares what can be configured in its ``public.py``: types,
        defaults and limits live in code, and only what the owner changes is
        stored. Subclasses set ``section_key`` (stable id, never renamed) and
        ``section_title`` (shown in the backoffice). Fields typed ``SecretStr``
        are secrets: stored encrypted and never shown (decision 32b).
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    section_key: ClassVar[str]
    section_title: ClassVar[str]


def is_secret_field(section: type[SettingsSection], field_name: str) -> bool:
    annotation = section.model_fields[field_name].annotation
    return annotation is SecretStr or SecretStr in get_args(annotation)


def plain_value(value: Any) -> Any:
    """The JSON-friendly form of a field value (secrets unwrapped)."""
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    return value
