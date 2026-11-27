"""Scheduled tasks (decision 21): a cron that starts a normal flow."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

from cronsim import CronSim, CronSimError


class MissedRun(StrEnum):
    """What to do when the orchestrator was off at the scheduled time."""

    RUN_ON_START = "run_on_start"  # once, however many were missed
    SKIP = "skip"  # wait for the next time


class InvalidCronError(ValueError):
    pass


@dataclass(frozen=True)
class ScheduleDefinition:
    """A scheduled task declared in code; ``cron`` and ``missed`` are the defaults the backoffice can change."""

    name: str
    title: str
    flow: str
    cron: str
    missed: MissedRun = MissedRun.RUN_ON_START


@dataclass
class Schedule:
    """The stored state of a scheduled task: its current cron and when it runs."""

    name: str
    cron: str
    missed: MissedRun
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_flow_id: str | None = None


def next_run_after(cron: str, after: datetime, timezone: str) -> datetime:
    """The first time ``cron`` matches after ``after`` (naive UTC), reading the cron in ``timezone``.

    Why it exists:
        Dates are stored in naive UTC, but «every day at 03:30» means 03:30 on
        the instance clock, also across daylight saving changes. A time that
        does not exist that day (the clock jumps) runs at the jump.

    Raises:
        InvalidCronError: the expression is not a valid cron.
    """
    zone = ZoneInfo(timezone)
    local = after.replace(tzinfo=UTC).astimezone(zone)
    try:
        upcoming = next(CronSim(cron, local))
    except (CronSimError, StopIteration) as error:
        raise InvalidCronError(f"Invalid cron {cron!r}: {error}") from error
    return upcoming.astimezone(UTC).replace(tzinfo=None)


def check_cron(cron: str) -> None:
    """Raises InvalidCronError when ``cron`` is not valid."""
    next_run_after(cron, datetime(2000, 1, 1), "UTC")


# --- the simple choices of the backoffice (decision 21: no cron typed by hand) ---------------

EVERY_HOURS_CHOICES = (1, 2, 3, 4, 6, 8, 12)  # divide the day evenly


class Frequency(StrEnum):
    DAILY = "daily"  # every day at hour:minute
    EVERY_HOURS = "every_hours"  # every N hours, at minute
    OTHER = "other"  # a cron the simple choices cannot show (only from code)


@dataclass(frozen=True)
class SimpleSchedule:
    frequency: Frequency
    hour: int = 0
    minute: int = 0
    every_hours: int = 1


def to_cron(simple: SimpleSchedule) -> str:
    """Raises InvalidCronError for values out of range or Frequency.OTHER."""
    if not 0 <= simple.minute <= 59:
        raise InvalidCronError("El minuto va de 0 a 59")
    if simple.frequency == Frequency.DAILY:
        if not 0 <= simple.hour <= 23:
            raise InvalidCronError("La hora va de 0 a 23")
        return f"{simple.minute} {simple.hour} * * *"
    if simple.frequency == Frequency.EVERY_HOURS:
        if simple.every_hours not in EVERY_HOURS_CHOICES:
            raise InvalidCronError(f"Cada cuántas horas: {', '.join(map(str, EVERY_HOURS_CHOICES))}")
        hours = "*" if simple.every_hours == 1 else f"*/{simple.every_hours}"
        return f"{simple.minute} {hours} * * *"
    raise InvalidCronError("Elige cada día o cada N horas")


def from_cron(cron: str) -> SimpleSchedule:
    """The simple choice a cron stands for, or Frequency.OTHER."""
    parts = cron.split()
    if len(parts) == 5 and parts[2:] == ["*", "*", "*"] and parts[0].isdigit():
        minute, hours = int(parts[0]), parts[1]
        if hours.isdigit():
            return SimpleSchedule(Frequency.DAILY, hour=int(hours), minute=minute)
        if hours == "*":
            return SimpleSchedule(Frequency.EVERY_HOURS, minute=minute, every_hours=1)
        if hours.startswith("*/") and hours[2:].isdigit() and int(hours[2:]) in EVERY_HOURS_CHOICES:
            return SimpleSchedule(Frequency.EVERY_HOURS, minute=minute, every_hours=int(hours[2:]))
    return SimpleSchedule(Frequency.OTHER)


def describe_cron(cron: str) -> str:
    """In words, for the backoffice (Spanish, like every UI text)."""
    simple = from_cron(cron)
    if simple.frequency == Frequency.DAILY:
        return f"Cada día a las {simple.hour:02d}:{simple.minute:02d}"
    if simple.frequency == Frequency.EVERY_HOURS:
        every = "Cada hora" if simple.every_hours == 1 else f"Cada {simple.every_hours} horas"
        return f"{every}, en el minuto {simple.minute}"
    return f"Programación propia ({cron})"
