class SettingsError(Exception):
    pass


class UnknownSectionError(SettingsError):
    pass


class SectionValidationError(SettingsError):
    def __init__(self, errors: list[tuple[str, str]]) -> None:
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))
        self.errors = errors


class EncryptionKeyError(SettingsError):
    """ENCRYPTION_KEY is missing or invalid, or a secret was encrypted with another key."""


class ChangeNotFoundError(SettingsError):
    pass
