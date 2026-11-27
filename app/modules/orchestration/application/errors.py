class FlowNotFoundError(LookupError):
    pass


class FlowStateError(ValueError):
    """The flow is not in a state that allows the action (e.g. cancelling a completed flow)."""


class ScheduleNotFoundError(LookupError):
    pass
