import threading
import time
from collections.abc import Callable
from typing import TypeVar

from pydantic import ValidationError

from app.modules.settings.application.errors import EncryptionKeyError
from app.modules.settings.domain.model import StoredValue
from app.modules.settings.domain.ports import SecretCipher
from app.modules.settings.domain.section import SettingsSection
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

S = TypeVar("S", bound=SettingsSection)

REFRESH_SECONDS = 60.0
RETRY_AFTER_ERROR_SECONDS = 5.0


class SettingsStore:
    """The configuration of this process, kept in memory (decision 32d).

    Why it exists:
        Code reads settings on hot paths (every reaction, every upload), so a
        read must never query MySQL. The stored changes are loaded on the first
        read and again when they are older than ``REFRESH_SECONDS`` (plan B of
        the NATS signal, which arrives in step 1.5), or at once after
        ``invalidate()``, which the process that saves a change calls.
        If loading fails, the last known values (or the code defaults) stay in
        use and the error is logged: configuration problems never take the API
        down. A stored value that no longer validates (the code changed its
        limits) or a secret that cannot be decrypted falls back to its default,
        with a log line.
    """

    def __init__(
        self,
        loader: Callable[[], list[StoredValue]],
        cipher_factory: Callable[[], SecretCipher],
        *,
        refresh_seconds: float = REFRESH_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._loader = loader
        self._cipher_factory = cipher_factory
        self._refresh_seconds = refresh_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._values: dict[str, dict[str, StoredValue]] = {}
        self._sections: dict[type[SettingsSection], SettingsSection] = {}
        self._next_refresh_at: float | None = None

    def get(self, section: type[S]) -> S:
        with self._lock:
            if self._next_refresh_at is None or self._clock() >= self._next_refresh_at:
                self._refresh_locked()
            cached = self._sections.get(section)
            if cached is None:
                cached = self._build(section)
                self._sections[section] = cached
            return cached  # type: ignore[return-value]

    def invalidate(self) -> None:
        with self._lock:
            self._next_refresh_at = None

    def refresh(self) -> None:
        with self._lock:
            self._refresh_locked()

    def _refresh_locked(self) -> None:
        try:
            rows = self._loader()
        except Exception:
            logger.exception("Could not load settings; keeping the last known values")
            self._next_refresh_at = self._clock() + RETRY_AFTER_ERROR_SECONDS
            return

        values: dict[str, dict[str, StoredValue]] = {}
        for row in rows:
            values.setdefault(row.section, {})[row.key] = row
        self._values = values
        self._sections = {}
        self._next_refresh_at = self._clock() + self._refresh_seconds

    def _build(self, section: type[S]) -> S:
        data = {}
        for key, row in self._values.get(section.section_key, {}).items():
            if key not in section.model_fields:
                continue
            if row.encrypted:
                try:
                    data[key] = self._cipher_factory().decrypt(row.value)
                except EncryptionKeyError:
                    logger.error(
                        "Could not decrypt a secret setting; using its default section=%s key=%s",
                        section.section_key,
                        key,
                    )
                    continue
            else:
                data[key] = row.value

        try:
            return section.model_validate(data)
        except ValidationError as error:
            invalid = {str(problem["loc"][0]) for problem in error.errors() if problem["loc"]}
            logger.warning(
                "Stored settings no longer valid; using their defaults section=%s keys=%s",
                section.section_key,
                ",".join(sorted(invalid)),
            )
            return section.model_validate({k: v for k, v in data.items() if k not in invalid})
