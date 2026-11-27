"""Orders the orchestration module runs itself."""

from app.shared.domain.events import JobOrder


class PurgeFlows(JobOrder):
    """Delete finished and dead flows older than their retention (decision 19)."""

    job_type = "orchestration.flows.purge"
    module = "orchestration"
