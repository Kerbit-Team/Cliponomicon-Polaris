"""Orders media runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class DeleteClipFiles(JobOrder):
    """Remove every file of a deleted clip: original, variants, thumbnail and leftovers of its processing."""

    job_type = "media.files.delete"
    module = "media"

    clip_id: UUID


class ProcessClip(JobOrder):
    """Make the variants and the thumbnail of a clip from its original.

    ``last_attempt`` comes from the orchestrator: a temporary failure leaves the
    clip «pending» while another attempt will come, and «failed» on the last one.
    """

    job_type = "media.clip.process"
    module = "media"

    clip_id: UUID
    attempt: int = 1
    last_attempt: bool = True


class NotifyClipReady(JobOrder):
    """Tell Discord that a public clip is ready, if the notice is on; otherwise nothing happens."""

    job_type = "media.discord.notify"
    module = "media"

    clip_id: UUID
