from cryptography.fernet import Fernet, InvalidToken

from app.modules.settings.application.errors import EncryptionKeyError
from app.modules.settings.domain.ports import SecretCipher


class FernetSecretCipher(SecretCipher):
    """Encrypt secret settings with ``ENCRYPTION_KEY`` (Fernet: AES-128-CBC + HMAC-SHA256).

    Why it exists:
        Decision 32b: secrets are stored encrypted with a key of their own,
        separate from ``SECRET_KEY`` so each can be rotated without breaking the
        other. ``app generate-key`` prints a key in the format Fernet expects.
        Errors never include the secret or the key.

    Raises:
        EncryptionKeyError: the key is missing or malformed, or the value was
        encrypted with another key.
    """

    def __init__(self, key: str | None) -> None:
        self._fernet: Fernet | None = None
        self._problem: str | None = None
        if not key:
            self._problem = "ENCRYPTION_KEY is not set; generate one with 'app generate-key'"
            return
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            self._problem = "ENCRYPTION_KEY is not valid; generate one with 'app generate-key'"

    def _require(self) -> Fernet:
        if self._fernet is None:
            raise EncryptionKeyError(self._problem)
        return self._fernet

    def encrypt(self, plain: str) -> str:
        return self._require().encrypt(plain.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._require().decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as error:
            raise EncryptionKeyError(
                "A secret setting was encrypted with another ENCRYPTION_KEY; write it again"
            ) from error
