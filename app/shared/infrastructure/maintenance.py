"""The maintenance mark in a NATS key-value bucket, and the cached view the API and the workers read (B-080)."""

import json
import threading
import time
from collections.abc import Callable
from datetime import datetime

from app.shared.domain.maintenance import MaintenanceState, MaintenanceSwitch, MaintenanceUnavailableError
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

BUCKET = "maintenance"
KEY = "state"
WATCH_SECONDS = 2.0
READ_TIMEOUT_SECONDS = 3.0


class NatsMaintenanceSwitch(MaintenanceSwitch):
    """The mark is one key of a JetStream key-value bucket, on the bus's own connection.

    Why it exists:
        A restore replaces the database, so the mark cannot live there; the
        API and every worker already talk to NATS. The bucket is created the
        first time maintenance is turned on: a missing bucket or key means off.
    """

    def __init__(self, bus, *, bucket: str = BUCKET, timeout_seconds: float = READ_TIMEOUT_SECONDS) -> None:
        self.bus = bus  # a JetStreamEventBus: it lends its connection with ``with_jetstream``
        self.bucket = bucket
        self.timeout_seconds = timeout_seconds

    def state(self) -> MaintenanceState | None:
        from nats.js.errors import NotFoundError

        async def _read(js):
            try:
                kv = await js.key_value(self.bucket)
                entry = await kv.get(KEY)
            except NotFoundError:  # no bucket, no key, or a deleted key
                return None
            return entry.value

        raw = self._run(_read)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return MaintenanceState(since=datetime.fromisoformat(data["since"]), reason=str(data.get("reason", "")))
        except (ValueError, KeyError, TypeError):
            # Someone wrote something else there: still a mark, so stay on the safe side.
            return MaintenanceState(since=datetime.min, reason=raw.decode("utf-8", "replace")[:200])

    def turn_on(self, state: MaintenanceState) -> None:
        from nats.js.api import KeyValueConfig, StorageType
        from nats.js.errors import BucketNotFoundError

        payload = json.dumps({"since": state.since.isoformat(), "reason": state.reason}).encode()

        async def _write(js):
            try:
                kv = await js.key_value(self.bucket)
            except BucketNotFoundError:
                kv = await js.create_key_value(KeyValueConfig(bucket=self.bucket, history=1, storage=StorageType.FILE))
            await kv.put(KEY, payload)

        self._run(_write)

    def turn_off(self) -> None:
        from nats.js.errors import NotFoundError

        async def _remove(js):
            try:
                kv = await js.key_value(self.bucket)
            except NotFoundError:
                return
            await kv.purge(KEY)

        self._run(_remove)

    def _run(self, work):
        try:
            return self.bus.with_jetstream(work, timeout=self.timeout_seconds)
        except Exception as error:
            raise MaintenanceUnavailableError(f"{type(error).__name__}: {error}") from error


def _in_background(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="maintenance-watch", daemon=True).start()


class MaintenanceWatch:
    """Whether maintenance is on, as last read; reads the mark again every ``watch_seconds`` in the background.

    Why it exists:
        The API asks on every request and each job runner on every round, so
        the answer comes from memory, kept fresh by a background loop. The
        first question reads the mark there and then (once per process), so a
        process started during a restore does not serve a request meanwhile.
        A mark that cannot be read counts as off (answer of 2026-12-08): NATS
        down must not close the instance.
    """

    def __init__(
        self,
        switch: MaintenanceSwitch,
        *,
        watch_seconds: float = WATCH_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        start: Callable[[Callable[[], None]], None] = _in_background,
    ) -> None:
        self.switch = switch
        self.watch_seconds = watch_seconds
        self.sleep = sleep
        self.start = start
        self._lock = threading.Lock()
        self._on = False
        self._started = False
        self._unreadable = False

    def is_on(self) -> bool:
        with self._lock:
            begin = not self._started
            self._started = True
        if begin:
            self.refresh()
            self.start(self._loop)
        with self._lock:
            return self._on

    def _loop(self) -> None:
        while True:
            self.sleep(self.watch_seconds)
            self.refresh()

    def refresh(self) -> None:
        try:
            on, unreadable = self.switch.state() is not None, False
        except Exception as error:
            on, unreadable = False, True
            if not self._unreadable:
                logger.warning("Cannot read the maintenance mark; counting it as off error=%s", error)
        with self._lock:
            if on != self._on:
                logger.info("Maintenance mode %s", "on" if on else "off")
            self._on, self._unreadable = on, unreadable
