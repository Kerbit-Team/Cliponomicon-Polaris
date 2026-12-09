"""Ports of the messaging plumbing: idempotent consumers (step 1.5a) and the event bus (step 1.5b)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.shared.domain.events import Envelope, Message


class ProcessedMessages(ABC):
    """Lets a consumer handle each message once (decision 13).

    Why it exists:
        Brokers deliver at least once, so a message can arrive twice. The
        consumer notes the id in the same transaction as its effect: if the
        effect is not saved, neither is the note, and the retry works.
    """

    @abstractmethod
    def first_time(self, consumer: str, message_id: str) -> bool:
        """Note the message for ``consumer``; False if it was already handled (then skip it)."""


EVENTS_STREAM = "EVENTS"
JOBS_STREAM = "JOBS"


class Outbox(ABC):
    """Writes a message in the caller's transaction, for code that is not an entity (the orchestrator).

    Why it exists:
        Entities hand their events to the unit of work. The orchestrator sends
        orders and must know each order's id to recognise its result, so it
        writes them here, with an id it chooses, in the same transaction as the
        step it updates. A retry starts from a clock, not a message, so the
        orchestrator can also give the flow's correlation and the cause.
    """

    @abstractmethod
    def add(
        self,
        message: Message,
        *,
        message_id: str | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
    ) -> str:
        """Queue ``message`` for the relay; returns its id. Correlation and causation default to the context."""


class PublishError(Exception):
    """The bus did not take the message (no connection, no stream for the subject); it stays in the outbox."""


@dataclass(frozen=True)
class StreamLimits:
    """Limits of the two streams (decision 10). Whoever starts the bus passes them, read from settings."""

    events_max_age_days: float = 7
    events_max_bytes: int = 1024**3
    jobs_max_bytes: int = 1024**3
    duplicate_window_seconds: float = 120


class BusMessage(ABC):
    """A message handed to a consumer. Until it is acked, the bus will deliver it again."""

    envelope: Envelope

    @abstractmethod
    def ack(self) -> None:
        """Handled: the bus will not deliver it again to this consumer (a job leaves the queue)."""

    @abstractmethod
    def retry(self, delay_seconds: float = 0) -> None:
        """Not handled now: deliver it again after ``delay_seconds``."""

    @abstractmethod
    def in_progress(self) -> None:
        """«Still on it»: restart the wait before the bus gives the message to someone else (decision 18)."""


@dataclass(frozen=True)
class Backlog:
    """A consumer's queue: messages not handed out yet, and handed out but not confirmed."""

    waiting: int
    in_flight: int


class EventBus(ABC):
    """The broker behind the outbox (decisions 10 and 11).

    Why it exists:
        Modules never talk to the broker: the unit of work writes the outbox,
        the relay publishes it here and consumers read from here. Behind this
        port is NATS JetStream; another broker (Kafka) would be another adapter.

        Subjects ``cliponomicon.events.>`` go to the ``EVENTS`` stream, where
        every consumer reads every message. ``cliponomicon.jobs.>`` go to
        ``JOBS``, a work queue: one consumer gets each job and it is deleted
        when acked. Signals are light notices outside both streams: if nobody
        listens they are lost, so they only speed up something that also polls.
    """

    @abstractmethod
    def ensure_streams(self, limits: StreamLimits) -> None:
        """Create the streams, or update their limits when they changed."""

    @abstractmethod
    def publish(self, subject: str, envelope: Envelope) -> None:
        """Store the message; a repeated ``envelope.id`` within the duplicate window is ignored.

        Raises:
            PublishError: the bus did not confirm it.
        """

    @abstractmethod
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
        """Messages for the durable ``consumer`` (created on first use); empty if none arrive in time.

        ``ack_wait_seconds``: how long a message may go unconfirmed (no ack, no ``in_progress``) before the bus
        delivers it again; None keeps the bus default. ``max_ack_pending``: how many messages the consumer may
        have handed out and unconfirmed at once; None keeps the bus default. Both apply when the consumer is
        created or updated (first fetch of the process).
        """

    @abstractmethod
    def signal(self, name: str) -> None:
        """Wake whoever waits for ``name`` (e.g. the relay after a commit). Does not wait and never raises."""

    @abstractmethod
    def wait_for_signal(self, name: str, timeout_seconds: float) -> bool:
        """Wait for ``name``; False on timeout. Signals sent before the first wait are not kept."""

    @abstractmethod
    def backlog(self, stream: str, consumer: str) -> "Backlog | None":
        """What waits for the durable ``consumer``; None while the consumer does not exist yet."""

    @abstractmethod
    def stored_messages(self, stream: str) -> int:
        """How many messages ``stream`` holds now (for JOBS, a work queue: the jobs not done yet)."""

    @abstractmethod
    def purge(self, stream: str) -> None:
        """Drop every message ``stream`` holds; its consumers stay (a restore, B-080)."""

    @abstractmethod
    def close(self) -> None:
        """Close the connection."""
