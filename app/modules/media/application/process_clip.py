"""First step of the clip processing flow: run ``ProcessVideo`` for one order (B-089)."""

from collections.abc import Callable
from contextlib import AbstractContextManager

from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.domain.jobs import ProcessClip
from app.modules.media.domain.media import PermanentProcessingError
from app.shared.domain.jobs import PermanentJobError
from app.shared.infrastructure.logging import job_id_context


class ProcessClipHandler:
    """Why it exists:
        The job runner only tells temporary from permanent failures by the
        exception: a missing or unreadable original becomes ``PermanentJobError``,
        so the orchestrator does not retry it. Each order gets its own database
        session (``open_process``), as an order may take minutes.

    Raises:
        PermanentJobError: the original is missing or unreadable.
        Any other transcoder error, which the orchestrator retries.
    """

    def __init__(self, open_process: Callable[[], AbstractContextManager[ProcessVideo]]) -> None:
        self.open_process = open_process

    def execute(self, order: ProcessClip) -> None:
        with self.open_process() as process:
            try:
                process.execute(
                    order.clip_id, raise_on_error=True, job_id=job_id_context.get(), last_attempt=order.last_attempt
                )
            except PermanentProcessingError as error:
                raise PermanentJobError(str(error)) from error
