"""How a flow is declared in code (decision on central orchestration: one flow per process)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.shared.domain.events import DomainEvent, JobOrder


@dataclass(frozen=True)
class StepDefinition:
    """One step: the order it sends, built from the flow's context."""

    name: str
    order: Callable[[dict[str, Any]], JobOrder]


def _whole_event(data: dict[str, Any]) -> dict[str, Any]:
    return dict(data)


@dataclass(frozen=True)
class FlowDefinition:
    """A flow: what starts it and its steps, run one after another.

    ``trigger`` is the event that starts it (None: only a schedule or a person
    starts it). ``context`` picks, from the event data, what the steps need;
    returning None means this event is not for this flow.
    """

    name: str
    steps: tuple[StepDefinition, ...]
    trigger: type[DomainEvent] | None = None
    context: Callable[[dict[str, Any]], dict[str, Any] | None] = field(default=_whole_event)

    def __post_init__(self) -> None:
        if not self.steps:
            raise ValueError(f"Flow {self.name} has no steps")
        names = [step.name for step in self.steps]
        if len(set(names)) != len(names):
            raise ValueError(f"Flow {self.name} repeats a step name")
