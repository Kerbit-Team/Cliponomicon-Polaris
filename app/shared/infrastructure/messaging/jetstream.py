import asyncio
import threading
from collections.abc import Callable, Coroutine
from typing import Any

import nats
from nats.js.api import AckPolicy, ConsumerConfig, RetentionPolicy, StorageType, StreamConfig
from nats.js.errors import NotFoundError
from pydantic import ValidationError

from app.shared.domain.events import EVENTS_SUBJECT_PREFIX, JOBS_SUBJECT_PREFIX, Envelope
from app.shared.domain.messaging import (
    EVENTS_STREAM,
    JOBS_STREAM,
    Backlog,
    BusMessage,
    EventBus,
    PublishError,
    StreamLimits,
)
from app.shared.infrastructure.logging import get_logger

logger = get_logger(__name__)

SIGNALS_SUBJECT_PREFIX = "cliponomicon.signals."
CALL_MARGIN_SECONDS = 10


async def _on_error(error: Exception) -> None:
    logger.warning("NATS error error_type=%s error=%s", type(error).__name__, error)


async def _on_disconnected() -> None:
    logger.info("Disconnected from NATS")


async def _on_reconnected() -> None:
    logger.info("Reconnected to NATS")


def _stream_for(subject: str) -> str | None:
    if subject.startswith(EVENTS_SUBJECT_PREFIX):
        return EVENTS_STREAM
    if subject.startswith(JOBS_SUBJECT_PREFIX):
        return JOBS_STREAM
    return None


class _JetStreamMessage(BusMessage):
    def __init__(self, bus: "JetStreamEventBus", msg, envelope: Envelope) -> None:
        self._bus = bus
        self._msg = msg
        self.envelope = envelope

    def ack(self) -> None:
        self._bus._call(self._msg.ack())

    def retry(self, delay_seconds: float = 0) -> None:
        self._bus._call(self._msg.nak(delay=delay_seconds or None))

    def in_progress(self) -> None:
        self._bus._call(self._msg.in_progress())


class JetStreamEventBus(EventBus):
    """NATS JetStream behind the ``EventBus`` port.

    Why it exists:
        ``nats-py`` is asyncio and the app is synchronous (routes, use cases,
        the worker). The adapter keeps one connection per process on an event
        loop of its own, in a daemon thread, and each sync method waits for its
        coroutine there. The connection opens on first use and reconnects by
        itself, so importing or building the bus never needs NATS running.
    """

    def __init__(self, url: str, *, connect_timeout_seconds: float = 2) -> None:
        self.url = url
        self.connect_timeout_seconds = connect_timeout_seconds
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()
        self._nc = None
        self._connect_lock: asyncio.Lock | None = None
        self._subscriptions: dict[tuple[str, str], Any] = {}
        self._signals: dict[str, threading.Event] = {}

    # --- plumbing -------------------------------------------------------------

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._start_lock:
            if self._loop is None:
                loop = asyncio.new_event_loop()
                thread = threading.Thread(target=loop.run_forever, name="jetstream-bus", daemon=True)
                thread.start()
                self._loop, self._thread = loop, thread
            return self._loop

    def _call(self, coroutine: Coroutine, timeout: float = CALL_MARGIN_SECONDS):
        future = asyncio.run_coroutine_threadsafe(coroutine, self._ensure_loop())
        return future.result(timeout)

    async def _connection(self):
        """The open connection, or a new one.

        Why it exists:
            With endless reconnects, ``nats.connect`` also retries the first
            connection forever. The first attempt gets a deadline instead, so a
            caller fails fast when NATS is down (the relay will try again);
            once connected, a dropped connection reconnects by itself.

        Raises:
            TimeoutError: NATS did not answer in time.
        """
        if self._connect_lock is None:
            self._connect_lock = asyncio.Lock()
        async with self._connect_lock:
            if self._nc is None or self._nc.is_closed:
                self._nc = await asyncio.wait_for(
                    nats.connect(
                        servers=[self.url],
                        name="cliponomicon",
                        connect_timeout=self.connect_timeout_seconds,
                        allow_reconnect=True,
                        max_reconnect_attempts=-1,
                        error_cb=_on_error,
                        disconnected_cb=_on_disconnected,
                        reconnected_cb=_on_reconnected,
                    ),
                    timeout=self.connect_timeout_seconds + 1,
                )
                self._subscriptions.clear()
            return self._nc

    async def _jetstream(self):
        return (await self._connection()).jetstream()

    def with_jetstream(self, work: Callable[[Any], Coroutine], timeout: float = CALL_MARGIN_SECONDS):
        """Run ``work(jetstream)`` on the bus's loop and wait for its result.

        Why it exists:
            Other NATS adapters of the process (the maintenance mark) share
            this connection and loop instead of opening their own.
        """

        async def _run():
            return await work(await self._jetstream())

        return self._call(_run(), timeout)

    # --- streams --------------------------------------------------------------

    def ensure_streams(self, limits: StreamLimits) -> None:
        configs = [
            StreamConfig(
                name=EVENTS_STREAM,
                subjects=[f"{EVENTS_SUBJECT_PREFIX}>"],
                retention=RetentionPolicy.LIMITS,
                max_age=limits.events_max_age_days * 86400,
                max_bytes=limits.events_max_bytes,
                storage=StorageType.FILE,
                num_replicas=1,
                duplicate_window=limits.duplicate_window_seconds,
            ),
            StreamConfig(
                name=JOBS_STREAM,
                subjects=[f"{JOBS_SUBJECT_PREFIX}>"],
                retention=RetentionPolicy.WORK_QUEUE,
                max_bytes=limits.jobs_max_bytes,
                storage=StorageType.FILE,
                num_replicas=1,
                duplicate_window=limits.duplicate_window_seconds,
            ),
        ]

        async def _ensure() -> None:
            js = await self._jetstream()
            for config in configs:
                try:
                    await js.stream_info(config.name)
                except NotFoundError:
                    await js.add_stream(config)
                    logger.info("Created stream stream=%s", config.name)
                else:
                    await js.update_stream(config)

        self._call(_ensure())

    # --- publish and consume --------------------------------------------------

    def publish(self, subject: str, envelope: Envelope) -> None:
        if _stream_for(subject) is None:
            raise PublishError(f"No stream takes the subject {subject}")
        payload = envelope.model_dump_json().encode()

        async def _publish() -> None:
            js = await self._jetstream()
            # Nats-Msg-Id: JetStream drops a repeat within the duplicate window (relay retries).
            await js.publish(subject, payload, timeout=5, headers={"Nats-Msg-Id": envelope.id})

        try:
            self._call(_publish())
        except Exception as error:
            raise PublishError(f"{type(error).__name__}: {error}") from error

    def fetch(
        self,
        consumer: str,
        subject_filter: str,
        *,
        max_messages: int = 10,
        timeout_seconds: float = 1,
        ack_wait_seconds: float | None = None,
        max_ack_pending: int | None = None,
    ) -> list[BusMessage]:
        stream = _stream_for(subject_filter)
        if stream is None:
            raise ValueError(f"No stream takes the subject {subject_filter}")

        async def _fetch():
            js = await self._jetstream()
            key = (consumer, subject_filter)
            subscription = self._subscriptions.get(key)
            if subscription is None:
                if ack_wait_seconds is not None or max_ack_pending is not None:
                    # Creates the consumer, or updates it if the values changed in the settings.
                    await js.add_consumer(
                        stream,
                        ConsumerConfig(
                            durable_name=consumer,
                            filter_subject=subject_filter,
                            ack_policy=AckPolicy.EXPLICIT,
                            ack_wait=ack_wait_seconds,
                            max_ack_pending=max_ack_pending,
                        ),
                    )
                subscription = await js.pull_subscribe(subject_filter, durable=consumer, stream=stream)
                self._subscriptions[key] = subscription
            try:
                return await subscription.fetch(max_messages, timeout=timeout_seconds)
            except TimeoutError:
                # No messages. nats-py raises its own subclass or, when the time runs out between its two requests, this one.
                return []

        received = []
        for msg in self._call(_fetch(), timeout=timeout_seconds + CALL_MARGIN_SECONDS):
            try:
                envelope = Envelope.model_validate_json(msg.data)
            except ValidationError:
                # Nothing can handle it, and retrying will not help: drop it, but say so.
                logger.error("Dropped a message that is not an envelope consumer=%s subject=%s", consumer, msg.subject)
                self._call(msg.term())
                continue
            received.append(_JetStreamMessage(self, msg, envelope))
        return received

    def backlog(self, stream: str, consumer: str) -> Backlog | None:
        async def _info() -> Backlog | None:
            js = await self._jetstream()
            try:
                info = await js.consumer_info(stream, consumer)
            except NotFoundError:
                return None
            return Backlog(waiting=info.num_pending or 0, in_flight=info.num_ack_pending or 0)

        return self._call(_info())

    def purge(self, stream: str) -> None:
        async def _purge() -> None:
            js = await self._jetstream()
            try:
                await js.purge_stream(stream)
            except NotFoundError:
                pass  # never created: nothing to drop

        self._call(_purge())

    def stored_messages(self, stream: str) -> int:
        async def _count() -> int:
            js = await self._jetstream()
            return (await js.stream_info(stream)).state.messages

        return self._call(_count())

    # --- signals --------------------------------------------------------------

    def signal(self, name: str) -> None:
        """Send without waiting: it runs after a commit, and a request must not wait for NATS (or its absence)."""

        async def _signal() -> None:
            nc = await self._connection()
            await nc.publish(f"{SIGNALS_SUBJECT_PREFIX}{name}", b"")
            await nc.flush(timeout=2)

        def _report(future) -> None:
            if not future.cancelled() and future.exception() is not None:
                logger.warning("Could not send a signal signal=%s error_type=%s", name, type(future.exception()).__name__)

        asyncio.run_coroutine_threadsafe(_signal(), self._ensure_loop()).add_done_callback(_report)

    def wait_for_signal(self, name: str, timeout_seconds: float) -> bool:
        event = self._signals.get(name)
        if event is None:
            event = threading.Event()

            async def _listen() -> None:
                async def _on_signal(_msg) -> None:
                    event.set()

                nc = await self._connection()
                await nc.subscribe(f"{SIGNALS_SUBJECT_PREFIX}{name}", cb=_on_signal)
                await nc.flush(timeout=2)

            self._call(_listen())
            self._signals[name] = event
        woken = event.wait(timeout_seconds)
        event.clear()
        return woken

    def close(self) -> None:
        if self._loop is None:
            return

        async def _close() -> None:
            # Not drain(): it waits for pull subscriptions that will never get more
            # fetches. Every call is synchronous, so nothing is left half done.
            if self._nc is not None and not self._nc.is_closed:
                await self._nc.close()

        try:
            self._call(_close(), timeout=5)
        except Exception:
            logger.warning("The bus connection did not close cleanly")
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            if self._thread is not None:
                self._thread.join(timeout=5)
            self._loop, self._thread, self._nc, self._connect_lock = None, None, None, None
            self._subscriptions.clear()
            self._signals.clear()
